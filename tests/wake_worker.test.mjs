// infra/wake-worker.js: the hourly Cloudflare cron that dispatches the autopilot. No network: fetch is faked.
import { test } from "node:test";
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import { resolve } from "node:path";

const mod = await import(pathToFileURL(resolve("infra/wake-worker.js")).href);
const env = { GITHUB_TOKEN: "gh-secret", GITHUB_REPO: "douphealth/aeo-optimization" };

test("dispatches the autopilot as a wake-up with slot auto on main", async () => {
  const seen = [];
  const status = await mod.wake(env, async (url, init) => { seen.push({ url, init }); return { status: 204 }; });
  assert.equal(status, 204);
  assert.equal(seen.length, 1);
  assert.equal(seen[0].url, "https://api.github.com/repos/douphealth/aeo-optimization/actions/workflows/aeo-autopilot.yml/dispatches");
  assert.equal(seen[0].init.method, "POST");
  assert.equal(seen[0].init.headers.Authorization, "Bearer gh-secret");
  assert.deepEqual(JSON.parse(seen[0].init.body), { ref: "main", inputs: { command: "autopilot", slot: "auto", wake: "true" } });
});

test("a refused dispatch throws with the status only, never the token", async () => {
  await assert.rejects(mod.wake(env, async () => ({ status: 403 })), (e) => e.message.includes("HTTP 403") && !e.message.includes("gh-secret"));
});

test("missing settings send nothing", async () => {
  let called = false;
  await assert.rejects(mod.wake({ GITHUB_REPO: "x/y" }, async () => { called = true; return { status: 204 }; }), /not configured/);
  await assert.rejects(mod.wake({ GITHUB_TOKEN: "t", GITHUB_REPO: "bad repo/../x" }, async () => { called = true; return { status: 204 }; }), /not configured/);
  assert.equal(called, false);
});

test("the Worker has a cron handler and no public fetch handler", async () => {
  assert.equal(typeof mod.default.scheduled, "function");
  assert.equal(mod.default.fetch, undefined);
  const waits = [];
  const realFetch = globalThis.fetch;
  globalThis.fetch = async () => ({ status: 204 });
  try {
    await mod.default.scheduled({}, env, { waitUntil: (p) => waits.push(p) });
    assert.equal(await waits[0], 204);
  } finally {
    globalThis.fetch = realFetch;
  }
});

test("accepts the current GitHub 200 workflow-dispatch response", async () => {
  const status = await mod.wake(env, async (_, init) => {
    assert.equal(init.headers["X-GitHub-Api-Version"],"2026-03-10");
    return {status:200};
  });
  assert.equal(status,200);
});
