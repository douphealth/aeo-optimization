// v22 (docs/engine-contracts.md C32.A): isolated acceptance of the control API in its production configuration.
// The real functions/api/[[path]].js against the production SQL in node:sqlite (a D1 stand-in), signed test JWTs and a
// fake GitHub. No Cloudflare, no network. Every check that lacks its evidence refuses everything but the pause.
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import { resolve } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { readFileSync } from "node:fs";

const { onRequest } = await import(pathToFileURL(resolve("functions/api/[[path]].js")).href);
const TEAM = "acme.cloudflareaccess.com", AUD = "aud-prod", HOST = "aeo.example.com";
const RSA = { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" };
const { publicKey, privateKey } = await crypto.subtle.generateKey(RSA, true, ["sign", "verify"]);
const jwk = { ...(await crypto.subtle.exportKey("jwk", publicKey)), kid: "k1" };
const b64u = (x) => Buffer.from(x).toString("base64url");
async function jwt(over = {}) {
  const h = b64u(JSON.stringify({ alg: "RS256", kid: "k1" }));
  const p = b64u(JSON.stringify({ aud: [AUD], email: "owner@example.com", iss: `https://${TEAM}`,
    exp: Math.floor(Date.now() / 1000) + 600, ...over }));
  return `${h}.${p}.${b64u(new Uint8Array(await crypto.subtle.sign("RSASSA-PKCS1-v1_5", privateKey, new TextEncoder().encode(`${h}.${p}`))))}`;
}
const TOKEN = await jwt();
const REV = "1".repeat(40);
const db = new DatabaseSync(":memory:");
db.exec(readFileSync("infra/growth-operations.sql", "utf8"));
const AEO_OPS = { prepare(query) {
  const st = db.prepare(query);
  const bind = (...a) => ({ first: () => st.get(...a), run: () => ({ meta: st.run(...a) }), all: () => ({ results: st.all(...a) }) });
  return { bind, ...bind() };
} };
const SITES_YAML = Buffer.from("sites:\n  - domain: a.com\n    name: A\n  - domain: b.com\n").toString("base64");
let gh, manifest;
beforeEach(() => {
  db.exec("DELETE FROM operations");
  gh = { files: {}, dispatches: 0, lost: false, compare: "identical", runs: [], runsStatus: 200, sitesYaml: 200 };
  manifest = { revision: REV, generated: new Date().toISOString(), sites: ["a.com", "b.com"], rollbacks: {}, drafts: {}, panels: {} };
});
globalThis.fetch = async (url, init = {}) => {
  url = String(url);
  if (url.endsWith("/cdn-cgi/access/certs")) return Response.json({ keys: [jwk] });
  const file = url.match(/\/contents\/control\/decisions\/(d-[0-9a-f]+)\.json$/)?.[1];
  if (file && init.method === "PUT") { gh.files[file] = 1; return Response.json({}, { status: 201 }); }
  if (file) return gh.files[file] ? Response.json({}) : new Response("{}", { status: 404 });
  if (url.includes("/contents/sites.yaml")) return gh.sitesYaml === 200 ? Response.json({ content: SITES_YAML }) : new Response("{}", { status: gh.sitesYaml });
  if (url.includes("/compare/")) return typeof gh.compare === "number" ? new Response("{}", { status: gh.compare }) : Response.json({ status: gh.compare });
  if (url.includes("/dispatches")) {
    gh.dispatches++;
    if (gh.lost) throw new Error("interrupted");
    return Response.json({ workflow_run_id: 100 + gh.dispatches });
  }
  if (url.includes("/actions/runs/")) return Response.json({ id: Number(url.split("/").pop()), status: "queued", conclusion: null });
  if (url.includes("/runs?")) return gh.runsStatus === 200 ? Response.json({ workflow_runs: gh.runs }) : new Response("{}", { status: gh.runsStatus });
  return new Response("", { status: 404 });
};
const PROD = { CF_ACCESS_TEAM_DOMAIN: TEAM, CF_ACCESS_AUD: AUD, GITHUB_TOKEN: "t", GITHUB_REPO: "o/r", DASHBOARD_HOST: HOST,
  ALLOWED_EMAILS: "owner@example.com", CF_PAGES_BRANCH: "main" };
async function call(path, body, { env = {}, host = HOST, origin = `https://${host}`, token = TOKEN, fetchSite } = {}) {
  const headers = { ...(token ? { "cf-access-jwt-assertion": token } : {}), ...(body ? { "content-type": "application/json" } : {}),
    ...(origin ? { origin } : {}), ...(fetchSite ? { "sec-fetch-site": fetchSite } : {}) };
  const ASSETS = { fetch: async () => (manifest === null ? new Response("", { status: 404 }) : Response.json(manifest)) };
  const request = new Request(`https://${host}/api/${path}`, { method: body ? "POST" : "GET", headers, body: body && JSON.stringify({ revision: REV, ...body }) });
  const res = await onRequest({ request, env: { AEO_OPS, ASSETS, ...PROD, ...env }, params: { path: path.split("?")[0].split("/") } });
  return { status: res.status, ...(await res.json()) };
}
const decide = (kind, target, decision, opts) => call("decide", { kind, target, decision }, opts);
const rows = () => db.prepare("SELECT COUNT(*) AS n FROM operations").get().n;
const age = (minutes) => db.prepare("UPDATE operations SET created=?").run(new Date(Date.now() - minutes * 60000).toISOString());


test("review: a site pause without a build manifest is not refused because GitHub's read of sites.yaml was rate-limited", async () => {
  manifest = null;
  gh.sitesYaml = 403;                       // secondary rate limit / abuse detection answer
  const r = await decide("site", "a.com", "pause");
  // today: 400 "Unknown scope" (the site is configured; the owner is told the scope is unknown)
  assert.equal(r.ok, true, JSON.stringify(r));
});

test("review: an owner who set up remote control without --emails (setup_remote leaves ALLOWED_EMAILS unset) can still pause", async () => {
  const r = await decide("site", "a.com", "pause", { env: { ALLOWED_EMAILS: "" } });
  // today: 403 "ALLOWED_EMAILS is not set on the Pages project" while infra/setup_remote.py prints "the buttons work"
  assert.equal(r.ok, true, JSON.stringify(r));
});
