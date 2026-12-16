// Remote control for the AEO dashboard (Cloudflare Pages Functions). See docs/control-and-refresh.md.
//
// GET  /api/session   {write, user, reason}
// POST /api/decide    {kind, target, decision, note}  -> writes control/decisions/<id>.json, starts a "control" run
//                     (note: up to 4000 characters; a refresh approval sends its evidence JSON there; an SEO meta
//                     decision is {kind: "seo_meta", target: page URL, decision: "set", note: '{"title", "description"}'}
//                     with the owner's own text, at most 60 and 155 characters, or decision "revert" with no note)
// POST /api/run       {command, site}                  -> starts a workflow run (allow-listed commands)
// GET  /api/runs      the last 10 runs of the autopilot workflow (signed-in users only)
// GET  /api/detail?file=data.json|pages.json|index.json  the private dashboard detail (signed-in users only, v18)
//
// Writes need ALL of: a Cloudflare Access login (the JWT is verified here, not just trusted), the Pages
// secrets GITHUB_TOKEN, GITHUB_REPO, CF_ACCESS_TEAM_DOMAIN and CF_ACCESS_AUD, and (if set) an email in
// ALLOWED_EMAILS. Anything missing means read-only, and the dashboard shows the equivalent command instead.
// With DASHBOARD_HOST set, requests to any other host (e.g. a preview deployment's hash.<project>.pages.dev)
// are refused. The committed decision says "owner", never the login email: the repository is public.

import { listOperations, submit } from "../lib/operations.js";
import { detailAllowed, privatePublication, readPrivateDetail } from "../lib/private_publication.js";

const WORKFLOW = "aeo-autopilot.yml";
const KINDS = {
  policy: ["set"], portfolio: ["pause", "resume"], refresh: ["approve", "reject"], action: ["done", "dismiss"], panel: ["approve"], weekly: ["approve"],
  site: ["pause", "resume"], fix: ["enable", "disable"], seo_meta: ["set", "revert"],
  prepared: ["approve", "revert"],
  journal: ["settle"],   // v22 review (C32.B): the owner settles a lost write answer by its op id (aeo/journal.py owner_settle)
};
const FIXES = ["faq_schema", "answer_box", "internal_links", "affiliate_rel", "meta_trim", "internal_redirect", "internal_404", "duplicate_draft", "refresh", "prune_noindex",
  "content_tier_a"];
FIXES.push("demand_draft");   // WordPress drafts from Search Console demand, never published (aeo/modules/demand.py)
FIXES.push("consolidate");   // merge thin, overlapping posts into the strongest one (aeo/modules/consolidate.py)
FIXES.push("seo_title");   // SEO titles from the page's own words (aeo/modules/seo_auto.py)
FIXES.push("seo_description");   // meta descriptions from the page's own sentences (aeo/modules/seo_auto.py)
// the owner's SEO title and meta description (aeo/modules/seo_meta.py refuses the same)
const SEO_MAX = { title: 60, description: 155 };
const URL_MAX = 300;
// a refresh approval carries the owner's evidence as JSON (docs/engine-contracts.md C3): refused, never cut,
// above this length, since a truncated note would no longer parse
const NOTE_MAX = 4000;
const COMMANDS = ["safe", "execute", "recovery", "revert-content", "autopilot", "daily", "control", "refresh", "crawl", "pull", "gsc", "indexation", "links", "plan",
  "standup", "weekly", "bing", "bing-submit", "triage", "fix", "publish-index", "generate"];

const json = (body, status = 200) => new Response(JSON.stringify(body), {
  status, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", "x-robots-tag": "noindex" },
});

function b64url(s) {
  s = s.replace(/-/g, "+").replace(/_/g, "/");
  return Uint8Array.from(atob(s + "===".slice((s.length + 3) % 4)), (c) => c.charCodeAt(0));
}

let certCache = { at: 0, team: "", keys: [] };
const SKEW_S = 60;   // clock drift allowed for a token's nbf / iat

async function accessUser(request, env) {
  const team = (env.CF_ACCESS_TEAM_DOMAIN || "").replace(/^https?:\/\//, "").replace(/\/$/, "");
  if (!team || !env.CF_ACCESS_AUD) return { error: "Cloudflare Access is not configured for remote control" };
  const token = request.headers.get("cf-access-jwt-assertion");
  if (!token) return { error: "no Cloudflare Access login on this request" };
  const [h, p, sig] = token.split(".");
  if (!h || !p || !sig) return { error: "malformed Access token" };
  let header, payload;
  try {
    header = JSON.parse(new TextDecoder().decode(b64url(h)));
    payload = JSON.parse(new TextDecoder().decode(b64url(p)));
  } catch { return { error: "malformed Access token" }; }
  if (certCache.team !== team || Date.now() - certCache.at > 3600e3) {
    const r = await fetch(`https://${team}/cdn-cgi/access/certs`);
    if (!r.ok) return { error: "could not load Access signing keys" };
    certCache = { at: Date.now(), team, keys: (await r.json()).keys || [] };
  }
  const jwk = certCache.keys.find((k) => k.kid === header.kid);
  if (!jwk || header.alg !== "RS256") return { error: "unknown Access signing key" };
  const key = await crypto.subtle.importKey("jwk", jwk, { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" }, false, ["verify"]);
  const ok = await crypto.subtle.verify("RSASSA-PKCS1-v1_5", key, b64url(sig), new TextEncoder().encode(`${h}.${p}`));
  if (!ok) return { error: "Access token signature is invalid" };
  const now = Math.floor(Date.now() / 1000);
  const aud = Array.isArray(payload.aud) ? payload.aud : [payload.aud];
  if (!aud.includes(env.CF_ACCESS_AUD)) return { error: "Access token is for another application" };
  // exp and iss are required (a token without them is refused, never trusted); nbf and iat, when present, may not lie
  // in the future beyond SKEW_S of clock drift
  const num = (v) => typeof v === "number" && Number.isFinite(v);
  if (!num(payload.exp)) return { error: "Access token without an expiry" };
  if (payload.exp < now) return { error: "Access login expired" };
  if (payload.nbf !== undefined && (!num(payload.nbf) || payload.nbf > now + SKEW_S)) return { error: "Access token not valid yet" };
  if (payload.iat !== undefined && (!num(payload.iat) || payload.iat > now + SKEW_S)) return { error: "Access token issued in the future" };
  if (typeof payload.iss !== "string" || !payload.iss) return { error: "Access token without an issuer" };
  if (payload.iss !== `https://${team}`) return { error: "Access token from another team" };
  const email = (payload.email || "").toLowerCase();
  const allowed = (env.ALLOWED_EMAILS || "").split(",").map((e) => e.trim().toLowerCase()).filter(Boolean);
  if (allowed.length && !allowed.includes(email)) return { error: `${email || "this account"} may not make changes` };
  return { email: email || "access-user" };
}

// Why this deployment may not write, or "" (v22, C32.A). Writes need the production deployment, proven positively:
// DASHBOARD_HOST set and equal to the request's host (a preview's <hash>.<project>.pages.dev never is), and, where
// Pages names the branch, the production branch. A preview given production secrets or the production D1 binding
// still cannot write or read the ledger through this API.
function productionGate(request, env) {
  const host = new URL(request.url).hostname.toLowerCase();
  const want = String(env.DASHBOARD_HOST || "").trim().toLowerCase();
  if (!want) return "DASHBOARD_HOST is not set on the Pages project: this deployment is read-only";
  if (host !== want) return `use https://${want}`;
  const branch = String(env.CF_PAGES_BRANCH || "");
  if (branch && branch !== String(env.PRODUCTION_BRANCH || "main")) return `a preview deployment (${branch}) is read-only`;
  return "";
}

async function operationalReader(request, env) {
  if (privatePublication(env)) {
    const gate = productionGate(request, env);
    if (gate) return { error: gate };
    if (!String(env.ALLOWED_EMAILS || "").split(",").some(e => e.trim())) {
      return { error: "Private publication requires an explicit owner allowlist" };
    }
  }
  return accessUser(request, env);
}

async function session(request, env) {
  const gate = productionGate(request, env);
  if (gate) return { write: false, user: null, reason: gate };
  const user = await operationalReader(request, env);
  if (user.error) return { write: false, user: null, reason: user.error };
  if (privatePublication(env)) return { write: false, user: user.email,
    reason: "Private publication is read-only until a private operation ledger is connected" };
  if (!env.GITHUB_TOKEN || !env.GITHUB_REPO) return { write: false, user: user.email, reason: "GITHUB_TOKEN and GITHUB_REPO are not set on the Pages project" };
  if (!env.AEO_OPS || !env.ASSETS) return {write:false, user:user.email, reason:"Operation storage or assets are unavailable"};
  // v22 (C32.A): the allow list is required for writes; an Access login alone is not the owner. v22 review: the
  // emergency pause stays available to a verified Access login on the production host (the brake never waits for a
  // setting); doctor flags the missing list (control/remote-setup.json)
  if (!(env.ALLOWED_EMAILS || "").split(",").some((e) => e.trim())) return { write: false, pause: true, user: user.email, reason: "ALLOWED_EMAILS is not set on the Pages project: only the emergency pause is accepted" };
  return { write: true, user: user.email, reason: "" };
}

// v22 review 2: which Access identity decided, without committing the login email (decision files are in the
// repository): "access:" and the first 12 hex digits of the email's SHA-256
async function actorOf(email) {
  const d = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(String(email).toLowerCase())));
  return "access:" + [...d].map((b) => b.toString(16).padStart(2, "0")).join("").slice(0, 12);
}

async function gh(env, path, init = {}) {
  return fetch(`https://api.github.com/repos/${env.GITHUB_REPO}${path}`, {
    ...init,
    headers: {
      authorization: `Bearer ${env.GITHUB_TOKEN}`, accept: "application/vnd.github+json",
      "x-github-api-version": "2022-11-28", ...init.headers, "user-agent": "aeo-dashboard", ...(init.body ? { "content-type": "application/json" } : {}),
    },
  });
}

function enc(s) {
  const bytes = new TextEncoder().encode(s);
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}
const dec = (b) => new TextDecoder().decode(Uint8Array.from(atob(b.replace(/\n/g, "")), (c) => c.charCodeAt(0)));

// null once saved, else {error, refused}: refused means GitHub said no and saved nothing (4xx). A 409 is GitHub's answer
// to two commits at once (an engine run pushing at the same moment): the same file is sent again, at most three times.
async function writeDecision(env, rec) {
  const body = JSON.stringify({ message: `Dashboard: ${rec.kind} ${rec.target} ${rec.decision}`, content: enc(JSON.stringify(rec, null, 1) + "\n"), branch: "main" });
  let r;
  for (let i = 0; i < 3; i++) {
    r = await gh(env, `/contents/control/decisions/${rec.id}.json`, { method: "PUT", body });
    if (r.status !== 409) break;
  }
  return r.ok ? null : { error: `GitHub write failed (${r.status})`, refused: r.status >= 400 && r.status < 500 };
}


// why an SEO meta note is refused, or "" ({"title"?, "description"?}: strings with text, within SEO_MAX, no "<")
function seoNote(note) {
  let data;
  try { data = JSON.parse(note); } catch { return "seo_meta note is not JSON"; }
  if (!data || typeof data !== "object" || Array.isArray(data)) return "seo_meta note must be an object";
  const keys = Object.keys(data);
  if (!keys.length || keys.some((k) => !Object.hasOwn(SEO_MAX, k))) return "seo_meta note holds title and/or description";
  for (const k of keys) {
    if (typeof data[k] !== "string") return `${k} must be text`;
    const text = data[k].split(/\s+/).filter(Boolean).join(" ");
    if (!text) return `${k} is empty`;
    if (text.length > SEO_MAX[k]) return `${k} is ${text.length} characters; the limit is ${SEO_MAX[k]}`;
    if (text.includes("<")) return `${k} contains '<'`;
  }
  return "";
}

// v22 (C32.A): a write proves it comes from this origin: the Origin header equal to it, or (a client that sends no
// Origin) Sec-Fetch-Site "same-origin". Neither header is no evidence and is refused.
function sameOrigin(request) {
  const origin = request.headers.get("origin");
  if (origin) return origin === new URL(request.url).origin;
  return request.headers.get("sec-fetch-site") === "same-origin";
}

export async function onRequest({ request, env, params }) {
  const route = (params.path || []).join("/");
  const host = new URL(request.url).hostname.toLowerCase();
  const home = String(env.DASHBOARD_HOST || "").trim().toLowerCase();   // trimmed as productionGate trims it
  if (home && host !== home) return json({ error: `use https://${home}` }, 403);
  try {
    if (route === "session" && request.method === "GET") return json(await session(request, env));
    if (route === "operations" && request.method === "GET") {
      const s = await session(request, env);
      if (!s.write) return json({error:s.reason},403);
      const operations = await listOperations(env, gh, new URL(request.url).searchParams.get("id"));
      const manifest = await env.ASSETS.fetch(new Request(new URL("/private/operations.json", request.url)));
      const receipts = manifest.ok ? (await manifest.json()).receipts || {} : {};
      return json({operations:operations.map(o=>({...o,receipts:receipts[o.run_id] || null}))});
    }
    if (route === "runs" && request.method === "GET") {
      const user = await operationalReader(request, env);
      if (user.error) return json({ runs: [], reason: user.error }, 403);
      if (!env.GITHUB_TOKEN || !env.GITHUB_REPO) return json({ runs: [], reason: "GITHUB_TOKEN and GITHUB_REPO are not set on the Pages project" });
      const r = await gh(env, `/actions/workflows/${WORKFLOW}/runs?per_page=10`);
      if (!r.ok) return json({ runs: [], reason: `GitHub ${r.status}` });
      const j = await r.json();
      return json({ runs: (j.workflow_runs || []).map((x) => ({ id: x.id, status: x.status, conclusion: x.conclusion, event: x.event,
        started: x.run_started_at || x.created_at, updated: x.updated_at, url: x.html_url, title: x.display_title })) });
    }
    // v18 (C27.D): the dashboard's private detail (dist/private/*.json) for a verified Access login only; the static
    // copy is not served directly (functions/private/[[path]].js answers 404)
    if (route === "detail" && request.method === "GET") {
      const user = await operationalReader(request, env);
      if (user.error) return json({ error: user.error }, 403);
      const file = new URL(request.url).searchParams.get("file") || "data.json";
      if (!detailAllowed(file)) return json({ error: "not found" }, 404);
      const headers = { "content-type": "application/json; charset=utf-8",
        "cache-control": "private, no-store", "x-robots-tag": "noindex", "x-content-type-options": "nosniff" };
      if (privatePublication(env)) {
        const d = await readPrivateDetail(env, file);
        if (d.status !== 200) return json({ error: d.error }, d.status);
        return new Response(d.body, { status: 200, headers });
      }
      if (!env.ASSETS) return json({ error: "no static assets binding" }, 500);
      const asset = await env.ASSETS.fetch(new Request(new URL("/private/" + file, request.url)));
      if (!asset.ok) return json({ error: "detail not built (" + asset.status + ")" }, 404);
      return new Response(asset.body, { status: 200, headers });
    }
    if (request.method !== "POST" || !["decide", "run"].includes(route)) return json({ error: "not found" }, 404);
    if (!sameOrigin(request) || !(request.headers.get("content-type") || "").includes("application/json")) return json({ error: "bad request" }, 400);
    const s = await session(request, env);
    const body = await request.json().catch(() => ({}));
    const brake = route === "decide" && ["site", "portfolio"].includes(String(body.kind || "")) && body.decision === "pause";
    if (!s.write && !(s.pause && brake)) return json({ error: s.reason }, 403);
    if (route === "decide") {
      const kind = String(body.kind || ""), decision = String(body.decision || "");
      // a page URL is refused, never cut, when too long: a cut URL would name another page
      const target = kind === "seo_meta" ? String(body.target || "") : String(body.target || "").slice(0, 200);
      if (!Object.hasOwn(KINDS, kind) || !KINDS[kind].includes(decision) || !target.trim()) return json({ error: "unknown decision" }, 400);
      if (kind === "fix" && !FIXES.includes(target.split(":")[1] || "")) return json({ error: "fix target is site:fix" }, 400);
      // v22 review 2: the request id of one open dead-letter line (the row names it); the engine settles only that line
      if (kind === "prepared" && !/^p-[0-9a-f]{40}$/.test(target)) return json({error:"Invalid prepared repair ID"},400);
      if (kind === "journal" && !/^[0-9a-f]{12}$/.test(target)) return json({ error: "journal target is the request id the dead-letter row names" }, 400);
      if (kind === "seo_meta" && (target.length > URL_MAX || !/^https?:\/\/[^\s/]+\.[^\s/]+(\/\S*)?$/i.test(target))) {
        return json({ error: "seo_meta target is the page's full URL" }, 400);
      }
      let note = String(body.note || "");
      if (note.length > NOTE_MAX) return json({ error: `note is over ${NOTE_MAX} characters` }, 400);
      if (kind === "seo_meta") {
        if (decision === "revert") note = "";
        else {
          const err = seoNote(note);
          if (err) return json({ error: err }, 400);
        }
      }
      if (kind === "policy") {
        let v;
        try { v = JSON.parse(note); } catch { return json({error:"Invalid limit"},400); }
        if (!v || !(v.limit === null || (Number.isInteger(v.limit) && v.limit >= 0 && v.limit <= 1000))
          || !Array.isArray(v.exclude) || v.exclude.length > 50 || v.exclude.some(p => typeof p !== "string" || !/^\/[^?#]{0,239}$/.test(p)))
          return json({error:"Use a 0–1000 limit or null and up to 50 URL paths"},400);
        note = JSON.stringify({limit:v.limit,exclude:v.exclude});
      }
      return await submit(env,request,gh,writeDecision,json,body.revision,{command:"control"},
        {at:new Date().toISOString(),by:"owner",...(s.user ? {actor:await actorOf(s.user)} : {}),kind,target,decision,note});
    }
    const command = String(body.command || "");
    if (!COMMANDS.includes(command)) return json({ error: "command not allowed" }, 400);
    const site = String(body.site || "").trim();
    if (site && !/^[a-z0-9.-]+\.[a-z]{2,}$/i.test(site)) return json({ error: "bad site" }, 400);
    const inputs = {command,...(site ? {site} : {}),...(command === "revert-content" ? {args:String(body.record || "")} : {}),
      ...(command === "autopilot" ? {slot:"auto"} : {})};
    return await submit(env,request,gh,writeDecision,json,body.revision,inputs);
  } catch (e) {
    return json({ error: "server error" }, 500);
  }
}
