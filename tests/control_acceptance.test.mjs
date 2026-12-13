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

test("production configuration: a signed-in owner on the production host decides and one run starts", async () => {
  assert.equal((await call("session")).write, true);
  const r = await decide("fix", "a.com:meta_trim", "disable");
  assert.equal(r.ok, true, JSON.stringify(r));
  assert.equal(gh.dispatches, 1);
});

test("signed out, wrong audience, another team or an email off the list: read-only, nothing recorded", async () => {
  for (const opts of [{ token: "" }, { token: await jwt({ aud: ["other"] }) }, { token: await jwt({ iss: "https://evil.cloudflareaccess.com" }) },
    { token: await jwt({ email: "intruder@example.com" }) }, { token: await jwt({ exp: 1 }) }]) {
    const r = await decide("site", "a.com", "pause", opts);
    assert.equal(r.status, 403, JSON.stringify(r));
  }
  assert.equal(rows(), 0);
  assert.equal(gh.dispatches, 0);
});

test("a preview deployment never writes or reads the ledger, even with production secrets and D1 bound", async () => {
  const preview = { host: "3f1a2b.aeo-optimization.pages.dev" };
  assert.equal((await decide("site", "a.com", "pause", preview)).status, 403);
  assert.equal((await call("operations", null, preview)).status, 403);
  // a branch build served on the production name (Pages names the branch): read-only
  assert.match((await call("session", null, { env: { CF_PAGES_BRANCH: "feature-x" } })).reason, /preview deployment/);
  assert.equal((await decide("site", "a.com", "pause", { env: { CF_PAGES_BRANCH: "feature-x" } })).status, 403);
  // no DASHBOARD_HOST: no evidence this is production, so read-only
  assert.match((await call("session", null, { env: { DASHBOARD_HOST: "" } })).reason, /DASHBOARD_HOST/);
  assert.equal((await decide("fix", "a.com:meta_trim", "disable", { env: { DASHBOARD_HOST: "" } })).status, 403);
  assert.equal((await call("operations", null, { env: { DASHBOARD_HOST: "" } })).status, 403);
  assert.equal(rows(), 0);
  assert.equal(gh.dispatches, 0);
});

test("ALLOWED_EMAILS is required for writes; without it only the pause is accepted (v22 review)", async () => {
  assert.match((await call("session", null, { env: { ALLOWED_EMAILS: "" } })).reason, /ALLOWED_EMAILS/);
  assert.equal((await decide("fix", "a.com:meta_trim", "disable", { env: { ALLOWED_EMAILS: " , " } })).status, 403);
  assert.equal((await call("run", { command: "crawl", site: "a.com" }, { env: { ALLOWED_EMAILS: "" } })).status, 403);
  assert.equal(rows(), 0);
  assert.equal((await decide("site", "a.com", "pause", { env: { ALLOWED_EMAILS: " , " } })).ok, true);
  // the brake still needs the Access login and the production host
  assert.equal((await decide("site", "b.com", "pause", { env: { ALLOWED_EMAILS: "" }, token: null })).ok, undefined);
  assert.equal((await decide("site", "b.com", "pause", { env: { ALLOWED_EMAILS: "" }, host: "x.aeo.pages.dev" })).ok, undefined);
});

test("CSRF: a cross-origin write, or one with no origin evidence at all, is refused (the pause too)", async () => {
  assert.equal((await decide("portfolio", "*", "pause", { origin: "https://evil.example" })).status, 400);
  assert.equal((await decide("portfolio", "*", "pause", { origin: "" })).status, 400);
  assert.equal((await decide("portfolio", "*", "pause", { origin: "", fetchSite: "cross-site" })).status, 400);
  assert.equal(rows(), 0);
  assert.equal((await decide("portfolio", "*", "pause", { origin: "", fetchSite: "same-origin" })).ok, true);
});

test("a replayed request and twenty identical concurrent requests are one dispatch", async () => {
  const all = await Promise.all(Array.from({ length: 20 }, () => call("run", { command: "crawl", site: "a.com" })));
  assert.equal(new Set(all.map((x) => x.operation.id)).size, 1);
  const again = await call("run", { command: "crawl", site: "a.com" });
  assert.equal(again.replay, true);
  assert.equal(gh.dispatches, 1);
});

test("a lost answer stays unknown while GitHub's run list cannot be read; it expires only on a list that was read", async () => {
  gh.lost = true;
  assert.equal((await call("run", { command: "recovery" })).operation.state, "unknown");
  gh.runsStatus = 502;
  age(31);
  const held = (await call("operations")).operations[0];
  assert.equal(held.state, "unknown");                                   // no evidence that no run started
  assert.match((await call("run", { command: "recovery" })).error, /unknown/);
  gh.runsStatus = 200;
  assert.deepEqual([(await call("operations")).operations[0].state], ["expired"]);
  assert.equal(gh.dispatches, 1);
});

test("main cannot be confirmed: every decision but the pause is refused", async () => {
  for (const status of [500, 404, "weird", "behind", "diverged"]) {
    gh.compare = status;
    const r = await decide("fix", "a.com:meta_trim", "enable");
    assert.ok([409, 503].includes(r.status), JSON.stringify(r));
    assert.equal((await call("run", { command: "safe" })).ok, undefined);
  }
  assert.equal(gh.dispatches, 0);
  assert.equal((await decide("site", "a.com", "pause")).ok, true);
  gh.compare = "ahead";                                                   // main moved on after the build: fine
  assert.equal((await decide("fix", "a.com:meta_trim", "enable")).ok, true);
});

test("a manifest without its fields refuses decisions cleanly; the pause still goes through", async () => {
  manifest = { revision: REV, generated: new Date().toISOString() };
  const r = await decide("fix", "a.com:meta_trim", "enable");
  assert.deepEqual([r.status, r.error], [503, "Unreadable revision manifest"]);
  assert.equal((await decide("site", "a.com", "pause")).ok, true);
});

test("a pause without the manifest needs a site sites.yaml on main configures", async () => {
  manifest = null;
  assert.equal((await decide("site", "a.com", "pause")).ok, true);
  assert.match((await decide("site", "zzz.com", "pause")).error, /Unknown scope/);
  // v22 review: a failed read of sites.yaml is no answer about the site: a domain-shaped name is accepted (the engine
  // pauses only what it configures), never "Unknown scope"; a name that is not a domain is still refused
  gh.sitesYaml = 500;
  assert.equal((await decide("site", "b.com", "pause")).ok, true);
  assert.equal((await decide("site", "not a domain", "pause")).ok, undefined);
  assert.equal((await decide("portfolio", "*", "pause")).ok, true);       // the whole portfolio names no site
});

test("a pause during an open operation on the same site is accepted", async () => {
  gh.lost = true;
  assert.equal((await decide("site", "a.com", "resume")).operation.state, "unknown");
  gh.lost = false;
  const p = await decide("site", "a.com", "pause");
  assert.equal(p.ok, true, JSON.stringify(p));
  assert.equal(gh.dispatches, 2);
});
