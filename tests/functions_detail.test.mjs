// v21 (C30.E): the private dashboard detail (GET /api/detail, functions/private/) under hostile requests.
// Run: node --test tests/   (no network: fetch is faked)
import { test } from "node:test";
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import { resolve } from "node:path";

const { onRequest } = await import(pathToFileURL(resolve("functions/api/[[path]].js")).href);
const blocked = await import(pathToFileURL(resolve("functions/private/[[path]].js")).href);

const TEAM = "acme.cloudflareaccess.com";
const AUD = "aud-123";
const RSA = { name: "RSASSA-PKCS1-v1_5", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" };
const { publicKey, privateKey } = await crypto.subtle.generateKey(RSA, true, ["sign", "verify"]);
const jwk = { ...(await crypto.subtle.exportKey("jwk", publicKey)), kid: "k1" };
const stranger = await crypto.subtle.generateKey(RSA, true, ["sign"]);
globalThis.fetch = async (url) => (String(url).endsWith("/cdn-cgi/access/certs") ? Response.json({ keys: [jwk] })
  : new Response("", { status: 404 }));

const b64u = (bytes) => Buffer.from(bytes).toString("base64url");
async function jwt(claims, key = privateKey) {
  const now = Math.floor(Date.now() / 1000);
  const payload = { aud: [AUD], email: "owner@example.com", iss: `https://${TEAM}`, exp: now + 600, ...claims };
  const h = b64u(new TextEncoder().encode(JSON.stringify({ alg: "RS256", kid: "k1" })));
  const p = b64u(new TextEncoder().encode(JSON.stringify(payload)));
  const sig = await crypto.subtle.sign("RSASSA-PKCS1-v1_5", key, new TextEncoder().encode(`${h}.${p}`));
  return `${h}.${p}.${b64u(new Uint8Array(sig))}`;
}

let asked = [];
const ASSETS = { fetch: async (r) => { asked.push(new URL(r.url).pathname); return Response.json({ full: true }); } };
const ENV = { CF_ACCESS_TEAM_DOMAIN: TEAM, CF_ACCESS_AUD: AUD, ASSETS };
async function detail(query, token, { env = ENV, host = "aeo.pages.dev", method = "GET", path = ["detail"] } = {}) {
  asked = [];
  const request = new Request(`https://${host}/api/${path.join("/")}${query}`, { method,
    headers: token ? { "cf-access-jwt-assertion": token } : {} });
  return onRequest({ request, env, params: { path } });
}

test("signed out, wrong audience, expired, wrong issuer, foreign signature or a bare token never read the detail", async () => {
  const now = Math.floor(Date.now() / 1000);
  const tokens = [undefined, await jwt({ aud: ["other-app"] }), await jwt({ exp: now - 5 }), await jwt({ exp: undefined }),
    await jwt({ iss: "https://evil.cloudflareaccess.com" }), await jwt({}, stranger.privateKey), "a.b", "x.y.z"];
  for (const t of tokens) {
    const r = await detail("?file=data.json", t);
    assert.equal(r.status, 403, String(t).slice(0, 20));
    assert.deepEqual(asked, []);
  }
  const unconfigured = await detail("?file=data.json", await jwt({}), { env: { ASSETS } });   // a preview without Access vars
  assert.equal(unconfigured.status, 403);
  assert.deepEqual(asked, []);
});

test("only the named files are read, whatever the encoding of the name", async () => {
  const t = await jwt({});
  for (const q of ["?file=../sites.yaml", "?file=%2e%2e%2fsites.yaml", "?file=..%2F..%2Fsites.yaml", "?file=private/data.json",
    "?file=%2Fprivate%2Fdata.json", "?file=data.json%00", "?file=DATA.JSON", "?file=data.json/", "?file=./data.json",
    "?file=data.json%2F..%2F..%2Fsites.yaml", "?file=%252e%252e%252fsites.yaml", "?file=pages.json%23", "?file="]) {
    const r = await detail(q, t);
    assert.equal(r.status, q === "?file=" ? 200 : 404, q);       // an empty name is the default data.json
    assert.deepEqual(asked, q === "?file=" ? ["/private/data.json"] : [], q);
  }
  const first = await detail("?file=pages.json&file=../sites.yaml", t);
  assert.equal(first.status, 200);
  assert.deepEqual(asked, ["/private/pages.json"]);
  const more = await detail("?file=more.json", t);
  assert.equal(more.status, 200);
  assert.deepEqual(asked, ["/private/more.json"]);
});

test("other methods and sub-paths of detail are not the detail", async () => {
  const t = await jwt({});
  assert.equal((await detail("?file=data.json", t, { method: "POST" })).status, 404);
  assert.equal((await detail("?file=data.json", t, { path: ["detail", ".."] })).status, 404);
  assert.equal((await detail("?file=data.json", t, { path: ["detail", "%2e%2e"] })).status, 404);
  assert.deepEqual(asked, []);
});

test("a preview or other host is refused when the dashboard host is set", async () => {
  const r = await detail("?file=data.json", await jwt({}), { env: { ...ENV, DASHBOARD_HOST: "aeo.example.com" }, host: "abc123.aeo.pages.dev" });
  assert.equal(r.status, 403);
  assert.deepEqual(asked, []);
});

test("the static private copy answers 404 to every direct request", async () => {
  for (const p of ["/private/data.json", "/private/%64ata.json", "/private/../private/pages.json", "/private/"]) {
    const r = await blocked.onRequest({ request: new Request(`https://aeo.pages.dev${p}`), params: {} });
    assert.equal(r.status, 404, p);
    assert.match(r.headers.get("cache-control"), /no-store/);
  }
});

test("v22 (C32.F): a site's part of more.json is detail too, and nothing else under sites/", async () => {
  const t = await jwt({});
  const ok = await detail("?file=sites/gearuptofit.com.json", t);
  assert.equal(ok.status, 200);
  assert.deepEqual(asked, ["/private/sites/gearuptofit.com.json"]);
  for (const q of ["?file=sites/../sites.yaml", "?file=sites/..%2Fsites.yaml", "?file=sites/a/b.json", "?file=sites/.json",
    "?file=sites/A.com.json", "?file=sites/a.com.json%00", "?file=sites%2F..%2Fdata.json"]) {
    const r = await detail(q, t);
    assert.equal(r.status, 404, q);
    assert.deepEqual(asked, [], q);
  }
});

// private-bound mode must never fall back to a legacy static detail or GitHub mutation.
test("private binding is an explicit owner-only immutable detail release", async () => {
  const token = await jwt({});
  const release = "a".repeat(32), digest = "b".repeat(64);
  const bytes = new TextEncoder().encode(JSON.stringify({ staged: true }));
  const r2Reads = [];
  const privateStore = { get: async (key) => {
    r2Reads.push(key);
    if (key.endsWith("manifest.json")) return {size: 512, text: async () => JSON.stringify({
      schema: "aeo-private-publication/1", release, dashboard: {"data.json": {size: bytes.length, sha256: digest}, "more.json": {size: bytes.length, sha256: digest}}
    })};
    if (/dashboard\/(data|more)\.json$/.test(key)) return {size: bytes.length, body: bytes, customMetadata: {sha256: digest}};
    return null;
  } };
  const env = {...ENV, DASHBOARD_HOST:"aeo.pages.dev", CF_PAGES_BRANCH:"main", ALLOWED_EMAILS:"owner@example.com",
    AEO_PUBLICATION_MODE:"private-bound", AEO_PRIVATE:privateStore, AEO_PRIVATE_RELEASE:release};
  for (const [q, jwtToken, options] of [
    ["?file=data.json", undefined, {env}],
    ["?file=data.json", await jwt({email:"else@example.com"}), {env}],
    ["?file=data.json", token, {env:{...env, ALLOWED_EMAILS:""}}],
    ["?file=data.json", token, {env:{...env, CF_PAGES_BRANCH:"preview"}}]
  ]) {
    assert.equal((await detail(q, jwtToken, options)).status, 403);
    assert.deepEqual(r2Reads, []);
    assert.deepEqual(asked, []);
  }
  assert.equal((await detail("?file=operations.json", token, {env})).status, 404);
  assert.deepEqual(r2Reads, []);
  const r = await detail("?file=data.json", token, {env});
  assert.equal(r.status, 200);
  assert.deepEqual(await r.json(), {staged:true});
  assert.match(r.headers.get("cache-control"), /no-store/);
  assert.deepEqual(r2Reads, ["aeo-snapshots/"+release+"/manifest.json", "aeo-snapshots/"+release+"/dashboard/data.json"]);
  assert.deepEqual(asked, []);

  r2Reads.length = 0;
  const more = await detail("?file=more.json", token, {env});
  assert.equal(more.status, 200);
  assert.deepEqual(await more.json(), {staged:true});
  assert.deepEqual(r2Reads, ["aeo-snapshots/"+release+"/manifest.json", "aeo-snapshots/"+release+"/dashboard/more.json"]);
  assert.deepEqual(asked, []);

  // A missing binding or incompatible metadata never reads ASSETS or a public file.
  assert.equal((await detail("?file=data.json", token, {env:{...env,AEO_PRIVATE:undefined}})).status, 503);
  assert.deepEqual(asked, []);
  const wrongObject = {get: async (key) => key.endsWith("manifest.json") ? privateStore.get(key)
    : {size:bytes.length,body:bytes,customMetadata:{sha256:"c".repeat(64)}}};
  assert.equal((await detail("?file=data.json", token, {env:{...env,AEO_PRIVATE:wrongObject}})).status, 503);
  assert.deepEqual(asked, []);

  for (const route of ["decide", "run"]) {
    const req = new Request("https://aeo.pages.dev/api/" + route, {
      method:"POST", headers:{"origin":"https://aeo.pages.dev","content-type":"application/json","cf-access-jwt-assertion":token},
      body:JSON.stringify({kind:"portfolio",target:"portfolio",decision:"pause"})
    });
    const res = await onRequest({request:req,env,params:{path:[route]}});
    assert.equal(res.status,403);
    assert.match((await res.json()).error, /private operation ledger/);
  }
  assert.deepEqual(asked, []);
});