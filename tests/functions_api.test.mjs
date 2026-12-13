// The dashboard's control API (functions/api/[[path]].js): Access JWT verification and GitHub writes.
// Run: node --test tests/   (no network: fetch is faked)
import { test } from "node:test";
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import { resolve } from "node:path";

const { onRequest } = await import(pathToFileURL(resolve("functions/api/[[path]].js")).href);

const TEAM = "acme.cloudflareaccess.com";
const AUD = "aud-123";
const { publicKey, privateKey } = await crypto.subtle.generateKey(
  { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" }, true, ["sign", "verify"]);
const jwk = { ...(await crypto.subtle.exportKey("jwk", publicKey)), kid: "k1" };
const other = await crypto.subtle.generateKey(
  { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" }, true, ["sign"]);

const b64u = (bytes) => Buffer.from(bytes).toString("base64url");
async function jwt(payload, key = privateKey) {
  const h = b64u(new TextEncoder().encode(JSON.stringify({ alg: "RS256", kid: "k1" })));
  const p = b64u(new TextEncoder().encode(JSON.stringify(payload)));
  const sig = await crypto.subtle.sign("RSASSA-PKCS1-v1_5", key, new TextEncoder().encode(`${h}.${p}`));
  return `${h}.${p}.${b64u(new Uint8Array(sig))}`;
}
const good = () => jwt({ aud: [AUD], email: "Owner@Example.com", iss: `https://${TEAM}`, exp: Math.floor(Date.now() / 1000) + 600 });
import { DatabaseSync } from "node:sqlite";
import { readFileSync } from "node:fs";
const db = new DatabaseSync(":memory:");
db.exec(readFileSync("infra/growth-operations.sql","utf8"));
const AEO_OPS = { prepare(query) {
  const st = db.prepare(query);
  const bind = (...a) => ({first:()=>st.get(...a),run:()=>({meta:st.run(...a)}),all:()=>({results:st.all(...a)})});
  return {bind, ...bind()};
}};
const revision = "1".repeat(40);
let dispatches=0, interrupted=false;
const ASSETS = {fetch:async()=>Response.json({revision,generated:new Date().toISOString(),
  sites:["a.com","plantastichaven.com"],rollbacks:{"ta-abc-1":"a.com"},
  drafts:{"r-3426-20261130":"abc","r-a-1-20261201":"def","r-a-2-20261201":"ghi"}})};
// v22 (C32.A): writes need the production host and the allow list, so the fixture configures both
const ENV = { AEO_OPS, ASSETS, CF_ACCESS_TEAM_DOMAIN: TEAM, CF_ACCESS_AUD: AUD, GITHUB_TOKEN: "t", GITHUB_REPO: "o/r",
  DASHBOARD_HOST: "aeo.pages.dev", ALLOWED_EMAILS: "owner@example.com" };

let calls = [];
let stored = {};
globalThis.fetch = async (url, init = {}) => {
  calls.push({ url: String(url), method: init.method || "GET", body: init.body });
  if (String(url).endsWith("/cdn-cgi/access/certs")) return Response.json({ keys: [jwk] });
  const m = String(url).match(/\/contents\/control\/decisions\/(d-[0-9a-f]+)\.json$/);
  if (m && init.method === "PUT") {
    if (stored[m[1]]) return Response.json({ message: "exists" }, { status: 422 });
    stored[m[1]] = JSON.parse(init.body).content;
    return Response.json({ content: {} }, { status: 201 });
  }
  if (String(url).endsWith("/git/ref/heads/main")) return Response.json({object:{sha:revision}});
  if (String(url).includes("/compare/")) return Response.json({status:"identical"});   // v22: main must be confirmed
  if (String(url).includes("/dispatches")) {
    dispatches++;
    if (interrupted) throw new Error("interrupted");
    return Response.json({workflow_run_id:100+dispatches});
  }
  if (String(url).includes("/actions/runs/")) return Response.json({id:Number(String(url).split("/").pop()),status:"completed",conclusion:"success"});
  if (String(url).includes("/runs?")) return Response.json({ workflow_runs: [{ id: 9, status: "completed", conclusion: "success", event: "schedule", run_started_at: "t", updated_at: "u", html_url: "h", display_title: "AEO" }] });
  return new Response("", { status: 404 });
};

function req(path, { method = "GET", token, body, origin } = {}) {
  const headers = new Headers();
  if (token) headers.set("cf-access-jwt-assertion", token);
  if (body) headers.set("content-type", "application/json");
  // v22 (C32.A): a browser write carries its Origin; a write without origin evidence is refused
  headers.set("origin", origin || "https://aeo.pages.dev");
  return new Request(`https://aeo.pages.dev/api/${path}`, { method, headers, body: body ? JSON.stringify({revision,...body}) : undefined });
}
const call = async (path, opts = {}, env = ENV) =>
  (await onRequest({ request: req(path, opts), env, params: { path: path.split("/") } })).json();

test("read-only without Access, a token, a valid signature, the right audience or an allowed email", async () => {
  assert.equal((await call("session", {}, {})).write, false);
  assert.match((await call("session")).reason, /no Cloudflare Access login/);
  assert.match((await call("session", { token: await jwt({ aud: [AUD], email: "a@b.c" }, other.privateKey) })).reason, /signature/);
  assert.match((await call("session", { token: await jwt({ aud: ["x"], email: "a@b.c" }) })).reason, /another application/);
  assert.match((await call("session", { token: await jwt({ aud: [AUD], exp: 1 }) })).reason, /expired/);
  assert.match((await call("session", { token: await good() }, { ...ENV, ALLOWED_EMAILS: "boss@example.com" })).reason, /may not make changes/);
  assert.match((await call("session", { token: await good() }, { ...ENV, GITHUB_TOKEN: "" })).reason, /GITHUB_TOKEN/);
});

test("a token without exp or iss, not valid yet, or issued in the future is refused", async () => {
  const now = Math.floor(Date.now() / 1000);
  const base = { aud: [AUD], email: "owner@example.com", iss: `https://${TEAM}`, exp: now + 600 };
  const reason = async (claims) => (await call("session", { token: await jwt(claims) })).reason;
  const { exp, ...noExp } = base;
  const { iss, ...noIss } = base;
  assert.match(await reason(noExp), /without an expiry/);
  assert.match(await reason({ ...base, exp: String(now + 600) }), /without an expiry/);
  assert.match(await reason(noIss), /without an issuer/);
  assert.match(await reason({ ...base, iss: "" }), /without an issuer/);
  assert.match(await reason({ ...base, iss: "https://evil.cloudflareaccess.com" }), /another team/);
  assert.match(await reason({ ...base, nbf: now + 600 }), /not valid yet/);
  assert.match(await reason({ ...base, nbf: "0" }), /not valid yet/);
  assert.match(await reason({ ...base, iat: now + 600 }), /issued in the future/);
  // within the 60-second skew, and in the past: accepted
  assert.equal((await call("session", { token: await jwt({ ...base, nbf: now + 30, iat: now + 30 }) })).write, true);
  assert.equal((await call("session", { token: await jwt({ ...base, nbf: now - 300, iat: now - 300 }) })).write, true);
});

test("a signed-in owner can decide; the decision is committed and a control run starts", async () => {
  calls = []; stored = {};
  const s = await call("session", { token: await good() });
  assert.deepEqual(s, { write: true, user: "owner@example.com", reason: "" });
  const out = await call("decide", { method: "POST", token: await good(), body: { kind: "refresh", target: "r-3426-20261130", decision: "approve" } });
  assert.equal(out.ok, true);
  assert.equal(out.decision.by, "owner");                                        // the login email is never committed
  const saved = JSON.parse(Buffer.from(stored[out.decision.id], "base64").toString("utf8"));
  assert.equal(saved.target, "r-3426-20261130");
  assert.ok(!JSON.stringify(saved).includes("example.com"));
  // v22 review 2: the Access identity that decided, as a hash of the login (never the email)
  assert.match(saved.actor, /^access:[0-9a-f]{12}$/);
  const dispatch = calls.find((c) => c.url.includes("/dispatches"));
  assert.deepEqual(JSON.parse(dispatch.body), { ref: "main", inputs: { command: "control", operation_id: out.operation.id } });
  await call("decide", { method: "POST", token: await good(), body: { kind: "action", target: "12", decision: "done" } });
  assert.equal(Object.keys(stored).length, 2);                                  // one file per decision
});

test("a refresh approval keeps its evidence note whole, up to 4000 characters", async () => {
  calls = []; stored = {};
  const base = JSON.stringify({ fact_checked: true, evidence: { e1: "" } }).length;
  const note = JSON.stringify({ fact_checked: true, evidence: { e1: "x".repeat(4000 - base) } });   // exactly 4000 characters
  assert.equal(note.length, 4000);
  const out = await call("decide", { method: "POST", token: await good(), body: { kind: "refresh", target: "r-a-1-20261201", decision: "approve", note } });
  assert.equal(out.ok, true);
  const saved = JSON.parse(Buffer.from(stored[out.decision.id], "base64").toString("utf8"));
  assert.equal(saved.note, note);                                                // stored whole, never cut
  const full = JSON.stringify({ fact_checked: true, evidence: { e1: "I measured 4 hours of sun." }, waived: "" });
  const ok = await call("decide", { method: "POST", token: await good(), body: { kind: "refresh", target: "r-a-2-20261201", decision: "approve", note: full } });
  assert.deepEqual(JSON.parse(JSON.parse(Buffer.from(stored[ok.decision.id], "base64").toString("utf8")).note), JSON.parse(full));
  const over = await call("decide", { method: "POST", token: await good(), body: { kind: "refresh", target: "r-a-1-20261201", decision: "approve", note: note + "y" } });
  assert.match(over.error, /over 4000 characters/);
  assert.equal(Object.keys(stored).length, 2);                                   // the refused one wrote nothing
});

test("bad requests are refused", async () => {
  const t = await good();
  assert.match((await call("decide", { method: "POST", token: t, body: { kind: "refresh", target: "x", decision: "publish" } })).error, /unknown decision/);
  assert.match((await call("decide", { method: "POST", token: t, body: { kind: "fix", target: "a.com:delete_all", decision: "enable" } })).error, /site:fix/);
  // the duplicate_draft switch exists (aeo/control.py FIXES): it is accepted, not refused as an unknown fix
  assert.equal((await call("decide", { method: "POST", token: t, body: { kind: "fix", target: "a.com:duplicate_draft", decision: "disable" } })).error, undefined);
  assert.equal((await call("decide", { method: "POST", token: t, origin: "https://evil.example", body: { kind: "action", target: "1", decision: "done" } })).error, "bad request");
  assert.match((await call("decide", { method: "POST", body: { kind: "action", target: "1", decision: "done" } })).error, /no Cloudflare Access login/);
  assert.match((await call("run", { method: "POST", token: t, body: { command: "rm -rf" } })).error, /not allowed/);
  assert.equal((await call("run", { method: "POST", token: t, body: { command: "crawl", site: "plantastichaven.com" } })).operation.command, "crawl");
  assert.equal((await call("nope")).error, "not found");
});

test("runs are listed to signed-in users only", async () => {
  const out = await call("runs", { token: await good() });
  assert.equal(out.runs[0].conclusion, "success");
  assert.match((await call("runs")).reason, /no Cloudflare Access login/);
  assert.deepEqual((await call("runs", { token: await good() }, { ...ENV, GITHUB_TOKEN: "" })).runs, []);
});

test("only the configured dashboard host is served", async () => {
  const out = await call("session", { token: await good() }, { ...ENV, DASHBOARD_HOST: "aeo-optimization.pages.dev" });
  assert.match(out.error, /use https:\/\/aeo-optimization\.pages\.dev/);
  assert.equal((await call("session", { token: await good() }, { ...ENV, DASHBOARD_HOST: "aeo.pages.dev" })).write, true);
});

test("an SEO meta decision carries the owner's text within the limits, and a long page URL is refused, never cut", async () => {
  const t = await good();
  const url = "https://plantastichaven.com/snake-plant-care/";
  const before = Object.keys(stored).length;
  const note = JSON.stringify({ title: "Snake plant care: water every 2 weeks", description: "How often to water a snake plant." });
  const out = await call("decide", { method: "POST", token: t, body: { kind: "seo_meta", target: url, decision: "set", note } });
  assert.equal(out.ok, true);
  const saved = JSON.parse(Buffer.from(stored[out.decision.id], "base64").toString("utf8"));
  assert.equal(saved.target, url);
  assert.deepEqual(JSON.parse(saved.note), JSON.parse(note));
  await call("operations", {token:t});
  const rev = await call("decide", { method: "POST", token: t, body: { kind: "seo_meta", target: url, decision: "revert", note: "ignored" } });
  assert.equal(JSON.parse(Buffer.from(stored[rev.decision.id], "base64").toString("utf8")).note, "");
  const refuse = async (body) => (await call("decide", { method: "POST", token: t, body: { kind: "seo_meta", target: url, decision: "set", ...body } })).error;
  assert.match(await refuse({ note: JSON.stringify({ title: "x".repeat(61) }) }), /title is 61 characters; the limit is 60/);
  assert.match(await refuse({ note: JSON.stringify({ description: "y".repeat(156) }) }), /limit is 155/);
  assert.match(await refuse({ note: JSON.stringify({ title: "a <b>" }) }), /contains '<'/);
  assert.match(await refuse({ note: JSON.stringify({ toString: "x" }) }), /title and\/or description/);
  assert.match(await refuse({ note: "{}" }), /title and\/or description/);
  assert.match(await refuse({ note: "not json" }), /not JSON/);
  assert.match(await refuse({ target: "snake-plant-care" }), /full URL/);
  assert.match(await refuse({ target: url + "x".repeat(300) }), /full URL/);
  assert.equal(Object.keys(stored).length, before + 2);                            // the refused ones wrote nothing
});

test("v18: the private detail needs a verified Access login and is read from dist/private only", async () => {
  const asked = [];
  const ASSETS = { fetch: async (r) => { asked.push(new URL(r.url).pathname); return Response.json({ full: true }); } };
  const detail = async (file, token, env = { ...ENV, ASSETS }) => onRequest({
    request: new Request(`https://aeo.pages.dev/api/detail?file=${file}`, { headers: token ? { "cf-access-jwt-assertion": token } : {} }),
    env, params: { path: ["detail"] } });
  const anon = await detail("data.json");
  assert.equal(anon.status, 403);
  assert.equal(asked.length, 0);
  const ok = await detail("pages.json", await good());
  assert.equal(ok.status, 200);
  assert.deepEqual(await ok.json(), { full: true });
  assert.match(ok.headers.get("cache-control"), /no-store/);
  assert.deepEqual(asked, ["/private/pages.json"]);
  assert.equal((await detail("growth-a.com.json")).status,403);
  assert.equal((await detail("growth-a.com.json",await good())).status,200);
  assert.equal((await detail("operations.json",await good())).status,404);
  assert.deepEqual(asked, ["/private/pages.json","/private/growth-a.com.json"]);
  assert.equal((await detail("../sites.yaml", await good())).status, 404);
  const blocked = await import(pathToFileURL(resolve("functions/private/[[path]].js")).href);
  assert.equal((await blocked.onRequest()).status, 404);
});
test("operation auth, competing submissions, revision, exact run and ambiguous dispatch",async()=>{
  const token=await good();
  assert.match((await call("operations")).error,/Access/);
  const send = body=>call("run",{method:"POST",token,body});
  const before=dispatches;
  assert.match((await send({command:"safe",revision:"2".repeat(40)})).error,/Stale/);
  assert.match((await send({command:"revert-content",record:"ta-abc-1",site:"plantastichaven.com"})).error,/rollback/);
  const batch=await Promise.all(Array.from({length:20},()=>send({command:"safe",site:"a.com"})));
  assert.equal(dispatches,before+1);
  assert.equal(new Set(batch.map(b=>b.operation.id)).size,1);
  const {operations}=await call("operations",{token});
  const row=operations.find(r=>r.id===batch[0].operation.id);
  assert.equal(row.state,"finished");
  assert.equal(row.run_id,101+before);
  assert.equal((await send({command:"safe",site:"a.com"})).replay,true);
  assert.equal(dispatches,before+1);
  interrupted=true;
  const lost=await send({command:"recovery"});
  interrupted=false;
  assert.equal(lost.operation.state,"unknown");
  assert.match((await send({command:"recovery"})).error,/unknown/);
  assert.equal(dispatches,before+2);
  assert.equal((await send({command:"revert-content",site:"a.com",record:"ta-abc-1"})).operation.state,"queued");
});
