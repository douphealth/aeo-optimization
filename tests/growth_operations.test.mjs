// The operations ledger and the pause guarantee (docs/engine-contracts.md C31.B, C31.C).
// Run: node --test tests/   (no network: fetch is faked)
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import { resolve } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { readFileSync } from "node:fs";

const { onRequest } = await import(pathToFileURL(resolve("functions/api/[[path]].js")).href);
const TEAM = "acme.cloudflareaccess.com", AUD = "aud-123";
const RSA = { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" };
const { publicKey, privateKey } = await crypto.subtle.generateKey(RSA, true, ["sign", "verify"]);
const jwk = { ...(await crypto.subtle.exportKey("jwk", publicKey)), kid: "k1" };
const b64u = (x) => Buffer.from(x).toString("base64url");
const head = b64u(JSON.stringify({ alg: "RS256", kid: "k1" }));
const claims = b64u(JSON.stringify({ aud: [AUD], email: "owner@example.com", iss: `https://${TEAM}`, exp: Math.floor(Date.now() / 1000) + 3600 }));
const token = `${head}.${claims}.${b64u(new Uint8Array(await crypto.subtle.sign("RSASSA-PKCS1-v1_5", privateKey, new TextEncoder().encode(`${head}.${claims}`))))}`;

const REV = "1".repeat(40);
const db = new DatabaseSync(":memory:");
const schema = readFileSync("infra/growth-operations.sql", "utf8");
db.exec(schema);
db.exec(schema);                                   // additive: a second run changes nothing
const AEO_OPS = { prepare(query) {
  const st = db.prepare(query);
  const bind = (...a) => ({ first: () => st.get(...a), run: () => ({ meta: st.run(...a) }), all: () => ({ results: st.all(...a) }) });
  return { bind, ...bind() };
} };
let gh;                                            // what the fake GitHub does and saw
let manifest;
beforeEach(() => {
  db.exec("DELETE FROM operations");
  gh = { main: REV, files: {}, dispatches: [], lost: false, refuse: 0, put: [], runs: [], compare: null };
  manifest = { revision: REV, generated: new Date().toISOString(), sites: ["a.com", "b.com"], rollbacks: {}, drafts: { "r-1": "f1" }, panels: { "a.com": "p1" } };
});
globalThis.fetch = async (url, init = {}) => {
  url = String(url);
  if (url.endsWith("/cdn-cgi/access/certs")) return Response.json({ keys: [jwk] });
  const file = url.match(/\/contents\/control\/decisions\/(d-[0-9a-f]+)\.json$/)?.[1];
  if (file && init.method === "PUT") {
    const status = gh.put.shift() || 201;
    if (status >= 400) return new Response("{}", { status });
    gh.files[file] = JSON.parse(Buffer.from(JSON.parse(init.body).content, "base64").toString("utf8"));
    gh.main = "9".repeat(40);                      // a decision is a commit on main
    return Response.json({}, { status });
  }
  if (file) return gh.files[file] ? Response.json({}) : new Response("{}", { status: 404 });
  if (url.endsWith("/git/ref/heads/main")) return Response.json({ object: { sha: gh.main } });
  if (url.includes("/contents/sites.yaml")) return Response.json({ content: Buffer.from("sites:\n  - domain: a.com\n  - domain: b.com\n").toString("base64") });
  if (url.includes("/compare/")) return gh.compare ? Response.json({ status: gh.compare }) : Response.json({ status: gh.main === REV ? "identical" : "ahead" });
  if (url.includes("/dispatches")) {
    gh.dispatches.push(JSON.parse(init.body).inputs);
    if (gh.refuse) return new Response("{}", { status: gh.refuse });
    if (gh.lost) throw new Error("interrupted");
    return Response.json({ workflow_run_id: 100 + gh.dispatches.length });
  }
  if (url.includes("/actions/runs/")) return Response.json({ id: Number(url.split("/").pop()), status: "queued", conclusion: null });
  if (url.includes("/runs?")) return Response.json({ workflow_runs: gh.runs });
  return new Response("", { status: 404 });
};
// v22 (C32.A): the production host, the allow list and a same-origin Origin header, as a browser on the dashboard sends
async function call(path, body, { env = {}, origin = "https://aeo.pages.dev" } = {}) {
  const headers = { "cf-access-jwt-assertion": token, ...(body ? { "content-type": "application/json" } : {}), origin };
  const ASSETS = { fetch: async () => (manifest === null ? new Response("", { status: 404 }) : Response.json(manifest)) };
  const request = new Request(`https://aeo.pages.dev/api/${path}`, { method: body ? "POST" : "GET", headers, body: body && JSON.stringify({ revision: REV, ...body }) });
  return (await onRequest({ request, env: { AEO_OPS, ASSETS, CF_ACCESS_TEAM_DOMAIN: TEAM, CF_ACCESS_AUD: AUD, GITHUB_TOKEN: "t", GITHUB_REPO: "o/r",
    DASHBOARD_HOST: "aeo.pages.dev", ALLOWED_EMAILS: "owner@example.com", ...env },
    params: { path: path.split("?")[0].split("/") } })).json();
}
const decide = (kind, target, decision, more) => call("decide", { kind, target, decision, ...more });
const age = (minutes) => db.prepare("UPDATE operations SET created=?").run(new Date(Date.now() - minutes * 60000).toISOString());
const count = () => Object.keys(gh.files).length;

test("a pause is accepted whatever happened to the build, main or the manifest", async () => {
  gh.main = "2".repeat(40);
  assert.equal((await decide("portfolio", "*", "pause")).ok, true);
  assert.equal((await decide("site", "a.com", "pause")).ok, true);
  manifest.generated = "2026-01-01T00:00:00Z";                                   // a stale snapshot
  assert.equal((await decide("site", "b.com", "pause")).ok, true);
  manifest.revision = "5".repeat(40);                                           // the tab is from another build
  assert.equal((await decide("site", "b.com", "pause", { revision: "6".repeat(40) })).ok, true);
  assert.equal((await decide("portfolio", "*", "pause", { revision: null })).ok, true);   // a build without a revision
  assert.match((await decide("site", "nope.com", "pause")).error, /Unknown scope/);       // the manifest knows the sites
  manifest = null;
  assert.equal((await decide("portfolio", "*", "pause", { revision: "7".repeat(40) })).ok, true);
  assert.equal((await decide("site", "a.com", "pause", { revision: "7".repeat(40) })).ok, true);
  assert.match((await decide("site", "../x", "pause")).error, /Unknown scope/);
  assert.match((await decide("portfolio", "a.com", "pause")).error, /Unknown scope/);
  assert.match((await decide("site", "a.com", "resume")).error, /manifest/);              // only a pause goes without one
  assert.equal(count(), 7);
});

test("a pause keeps the login and same-origin checks, and a repeated click is one operation", async () => {
  assert.equal((await call("decide", { kind: "portfolio", target: "*", decision: "pause" }, { origin: "https://evil.example" })).error, "bad request");
  assert.match((await call("decide", { kind: "portfolio", target: "*", decision: "pause" }, { env: { CF_ACCESS_AUD: "other" } })).error, /another application/);
  assert.equal(count(), 0);
  const all = await Promise.all(Array.from({ length: 20 }, () => decide("portfolio", "*", "pause")));
  assert.equal(new Set(all.map((x) => x.operation.id)).size, 1);
  assert.equal((await decide("portfolio", "*", "pause")).replay, true);
  assert.equal(gh.dispatches.length, 1);
  assert.equal(count(), 1);
  age(5);                                                                       // later it is a new stop, never a replay
  assert.equal((await decide("portfolio", "*", "pause")).replay, false);
  assert.equal(count(), 2);
});

test("an unresolved operation on the target never blocks a pause, and a pause whose save failed can be sent again", async () => {
  gh.lost = true;
  assert.equal((await decide("site", "a.com", "resume")).operation.state, "unknown");
  assert.equal((await decide("site", "a.com", "pause")).ok, true);
  age(2);
  assert.equal((await decide("site", "a.com", "pause")).replay, false);          // the first pause is still unknown
  gh.put = [500];
  assert.match((await decide("portfolio", "*", "pause")).error, /GitHub write failed \(500\)/);
  assert.equal((await decide("portfolio", "*", "pause")).ok, true);
  gh.put = [409, 409];                                                          // an engine run pushed at the same moment
  assert.equal((await decide("site", "b.com", "pause")).ok, true);
});

test("decisions on different targets work back to back, and after an engine commit", async () => {
  assert.equal((await decide("fix", "a.com:meta_trim", "disable")).ok, true);
  assert.equal((await decide("fix", "a.com:internal_links", "disable")).ok, true);
  assert.equal((await decide("refresh", "r-1", "approve")).ok, true);
  assert.equal((await decide("panel", "a.com:1,3", "approve")).ok, true);
  assert.equal((await call("run", { command: "recovery" })).ok, true);
  const saved = Object.values(gh.files);
  assert.equal(saved.length, 4);
  assert.equal(saved.find((x) => x.kind === "refresh").fingerprint, "f1");      // bound to what the build showed
  assert.equal(saved.find((x) => x.kind === "panel").fingerprint, "p1");
  assert.match((await decide("refresh", "r-gone", "approve")).error, /Draft no longer/);
  assert.match((await decide("panel", "b.com:1", "approve")).error, /Proposal no longer/);
});

test("another build, an old snapshot or a branch build still refuses everything but a pause", async () => {
  assert.match((await decide("site", "a.com", "resume", { revision: "2".repeat(40) })).error, /Stale snapshot/);
  manifest.generated = new Date(Date.now() - 49 * 3600000).toISOString();
  assert.match((await decide("fix", "a.com:meta_trim", "enable")).error, /Stale snapshot/);
  manifest.generated = new Date().toISOString();
  for (const status of ["behind", "diverged"]) {
    gh.compare = status;
    assert.match((await decide("fix", "a.com:meta_trim", "enable")).error, /not from the main branch/);
    assert.match((await call("run", { command: "safe" })).error, /not from the main branch/);
  }
  assert.equal(count(), 0);
  assert.equal(gh.dispatches.length, 0);
});

test("pause, resume, pause on one build are three decisions", async () => {
  const ids = [];
  for (const d of ["pause", "resume", "pause"]) {
    const r = await decide("site", "a.com", d);
    assert.equal(r.ok, true, JSON.stringify(r));
    assert.equal(r.replay, false);
    ids.push(r.decision.id);
  }
  assert.deepEqual(ids.map((x) => gh.files[x].decision), ["pause", "resume", "pause"]);
  assert.equal(gh.dispatches.length, 3);
  const twice = await Promise.all(Array.from({ length: 20 }, () => decide("fix", "a.com:meta_trim", "disable")));
  assert.equal(new Set(twice.map((x) => x.operation.id)).size, 1);
  assert.equal(gh.dispatches.length, 4);
});

test("a lost dispatch answer is settled by the run it started, and never sent again", async () => {
  gh.lost = true;
  const lost = await call("run", { command: "crawl", site: "a.com" });
  assert.equal(lost.operation.state, "unknown");
  const at = new Date().toISOString();
  assert.equal(gh.dispatches[0].operation_id, lost.operation.id);
  gh.runs = [{ id: 7, display_title: "AEO autopilot: crawl b.com [op:" + lost.operation.id + "]", created_at: at, status: "queued" },
    { id: 8, display_title: "AEO autopilot: crawl a.com", created_at: at, status: "completed", conclusion: "success" },
    { id: 9, display_title: "AEO autopilot: crawl a.com [op:" + lost.operation.id + "]", created_at: at, status: "completed", conclusion: "success" }];
  const row = (await call("operations")).operations[0];
  assert.deepEqual([row.state, row.run_id], ["finished", 9]);
  assert.equal(gh.dispatches.length, 1);
  // two candidates: not a guess
  const ambiguous = await call("run", { command: "bing", site: "a.com" });
  gh.runs = [10, 11].map((id) => ({ id, display_title: "AEO autopilot: bing a.com [op:" + ambiguous.operation.id + "]", created_at: at, status: "queued" }));
  assert.equal((await call("operations")).operations.find((x) => x.command === "bing").state, "unknown");
});

test("an unknown without a run leaves the active set as outcome unknown; the owner may then ask again", async () => {
  gh.lost = true;
  await call("run", { command: "recovery" });
  assert.match((await call("run", { command: "recovery" })).error, /unknown/);
  age(31);
  const row = (await call("operations")).operations[0];
  assert.deepEqual([row.state, row.conclusion, row.run_id], ["expired", "outcome unknown", null]);
  assert.equal(gh.dispatches.length, 1);                                        // nothing is sent again on its own
  gh.lost = false;
  const again = await call("run", { command: "recovery" });
  assert.deepEqual([again.ok, again.replay], [true, false]);
  assert.equal(gh.dispatches.length, 2);
});

test("a decision that was never saved fails and can be repeated; one that was saved is found", async () => {
  gh.put = [500];
  assert.match((await decide("fix", "a.com:meta_trim", "disable")).error, /Reconcile/);
  assert.match((await decide("fix", "a.com:meta_trim", "disable")).error, /unknown/);     // GitHub may still have saved it
  age(3);
  assert.equal((await decide("fix", "a.com:meta_trim", "disable")).ok, true);             // the file is not there: not saved
  gh.put = [403];
  assert.match((await decide("fix", "a.com:internal_links", "disable")).error, /403/);
  assert.equal((await decide("fix", "a.com:internal_links", "disable")).ok, true);        // refused: nothing was saved
  gh.put = [500];
  await decide("fix", "b.com:meta_trim", "disable");
  const { id } = db.prepare("SELECT id FROM operations WHERE target='b.com:meta_trim'").get();
  gh.files["d-" + id.slice(0, 32)] = {};                                        // saved, only the answer was an error
  age(3);
  const found = await decide("fix", "b.com:meta_trim", "disable");
  assert.deepEqual([found.ok, found.replay, found.decision.id], [true, true, "d-" + id.slice(0, 32)]);
});

test("the workflow titles a dispatched run the way the ledger looks for it", () => {
  const wf = readFileSync(".github/workflows/aeo-autopilot.yml", "utf8");
  assert.ok(wf.includes("format('AEO autopilot: {0}{1}{2}{3}', inputs.command"));
  assert.ok(wf.includes("format(' [op:{0}]', inputs.operation_id)"));
  // the run job's block exactly; `queue` (single | max) is documented on docs.github.com (workflow syntax, concurrency):
  // tests/test_v23_workflows.py checks every block uses documented keys only
  assert.match(wf, /\n    concurrency:\n      group: aeo-engine\n      queue: max\n      cancel-in-progress: false\n/);
  assert.ok(wf.includes("github.ref == 'refs/heads/main'"));
});

test("an older active operation is reconciled even outside the last fifty rows", async () => {
  gh.lost = true;
  const lost = await call("run", {command:"crawl",site:"a.com"});
  age(40);
  const at = new Date().toISOString();
  for (let i=0;i<55;i++) db.prepare("INSERT INTO operations (id,created,revision,command,site,target,decision,state,resource) VALUES (?,?,?,?,?,?,?,?,?)")
    .run("completed-"+i,at,REV,"crawl","b.com","","","finished","c-"+i);
  gh.runs = [{id:901,display_title:"AEO autopilot: crawl a.com [op:"+lost.operation.id+"]",created_at:at,status:"completed",conclusion:"success"}];
  const row = (await call("operations")).operations.find(x=>x.id===lost.operation.id);
  assert.equal(row.state,"finished");
  assert.equal(row.run_id,901);
});

test("incomplete or ambiguous correlation never permits replay by age", async () => {
  gh.lost = true;
  const lost = await call("run",{command:"crawl",site:"a.com"});
  age(45);
  const at = new Date().toISOString();
  gh.runs = [41,42].map(id=>({id,display_title:"AEO autopilot: crawl a.com [op:"+lost.operation.id+"]",created_at:at,status:"queued"}));
  assert.equal((await call("operations")).operations[0].state,"unknown");
  assert.match((await call("run",{command:"crawl",site:"a.com"})).error,/unknown/);
  assert.equal(gh.dispatches.length,1);
});

test("prepared approval binds to an exact proposal in the authenticated build", async () => {
  const pid="p-"+"a".repeat(40);
  manifest.prepared={[pid]:"a.com"};
  assert.equal((await decide("prepared",pid,"approve")).ok,true);
  assert.match((await decide("prepared","p-"+"b".repeat(40),"approve")).error,/no longer available/);
  assert.match((await decide("prepared",pid,"revert")).error,/no longer available/);
  manifest.prepared_reverts={[pid]:"a.com"};
  assert.equal((await decide("prepared",pid,"revert")).ok,true);
});
