// Only opaque identifiers and lifecycle metadata in D1. Never keep notes or JWTs here.
// Contract: docs/engine-contracts.md C31.B (ledger) and C31.C (the pause guarantee).
const hash = async value => [...new Uint8Array(await crypto.subtle.digest("SHA-256",
  new TextEncoder().encode(JSON.stringify(value))))].map(n => n.toString(16).padStart(2, "0")).join("");
const active = ["requested", "queued", "running", "unknown"];
const PENDING_MS = 120000;          // a request still without an answer after this is "unknown"
const EXPIRE_MS = 30 * 60000;       // an "unknown" without a workflow run leaves the active set after this
const PAUSE_REPLAY_MS = 60000;      // a repeated pause is the same click only this long
const SNAPSHOT_MS = 48 * 3600000;
const DOMAIN = /^[a-z0-9-]+(\.[a-z0-9-]+)+$/i;
const sql = (env, q, ...values) => env.AEO_OPS.prepare(q).bind(...values);
const read = (env, id) => sql(env, "SELECT * FROM operations WHERE id=?", id).first();
// the title aeo-autopilot.yml (run-name) gives a dispatched run: the only link back when the dispatch answer was lost
const runTitle = row => "AEO autopilot: " + (row.decision ? "control" : row.command) + (row.site ? " " + row.site : "");

// The run a lost dispatch answer started, or null: same title, created within two minutes of the request, the only
// such run, and not already another operation's. undefined when GitHub's run list could not be read (v22, C32.A):
// an unread list is no evidence that no run started, so the operation stays unknown and never expires on it.
async function findRun(row, env, gh) {
  const at = Date.parse(row.created);
  const response = await gh(env, "/actions/workflows/aeo-autopilot.yml/runs?event=workflow_dispatch&per_page=100&created=" +
    encodeURIComponent(">=" + new Date(at - 5000).toISOString().slice(0, 19) + "Z"));
  if (!response?.ok) return undefined;
  const hits = [];
  for (const run of (await response.json()).workflow_runs || []) {
    const started = Date.parse(run.created_at);
    if (run.display_title !== runTitle(row) || !(started >= at - 5000 && started <= at + PENDING_MS)) continue;
    if (!(await sql(env, "SELECT id FROM operations WHERE run_id=?", run.id).first())) hits.push(run);
  }
  return hits.length === 1 ? hits[0] : null;
}

// Nothing here sends a request again: an operation only learns what happened to it.
async function reconcile(row, env, gh) {
  if (!active.includes(row.state)) return row;
  const age = Date.now() - Date.parse(row.created);
  let state = row.state, conclusion = null, runId = row.run_id, recorded = row.recorded, run = null;
  if (runId) {
    const response = await gh(env, "/actions/runs/" + runId);
    if (!response.ok) return row;
    run = await response.json();
    if (run.id !== runId) return row;
  } else if (age > PENDING_MS || state === "unknown") {
    state = "unknown";
    if (row.decision && !recorded && age > PENDING_MS) {       // was the decision file written?
      const file = await gh(env, "/contents/control/decisions/d-" + row.id.slice(0, 32) + ".json");
      if (file.ok) recorded = 1;
      else if (file.status === 404) [state, conclusion] = ["failed", "decision not recorded"];
    }
    if (state === "unknown") run = await findRun(row, env, gh);
    if (run) runId = run.id;
    else if (run === null && state === "unknown" && age > EXPIRE_MS) [state, conclusion] = ["expired", "outcome unknown"];
  }
  if (run) {
    conclusion = run.conclusion || null;
    // Success confirms the workflow only. No inference about saves or live changes.
    state = run.status === "completed" ? (conclusion === "success" ? "finished" : conclusion === "cancelled" ? "cancelled" : "failed")
      : run.status === "in_progress" ? "running" : "queued";
  }
  if (state !== row.state || runId !== row.run_id || recorded !== row.recorded) {
    await sql(env, "UPDATE operations SET state=?, conclusion=?, run_id=?, recorded=? WHERE id=? AND state=?",
      state, conclusion, runId, recorded, row.id, row.state).run();
    return read(env, row.id);
  }
  return row;
}

export async function listOperations(env, gh, id) {
  if (id && !/^[0-9a-f]{64}$/.test(id)) return [];
  const rows = id ? [await read(env, id)].filter(Boolean)
    : (await env.AEO_OPS.prepare("SELECT * FROM operations ORDER BY created DESC LIMIT 50").all()).results;
  for (const row of rows.filter(r => active.includes(r.state)).slice(0, 5))
    Object.assign(row, await reconcile(row, env, gh));
  return rows;
}

// Why the snapshot the owner acted on does not support this request, or null. Main may have moved on since the build
// (every decision and every engine run commits to it): what is acted on is checked by name here and again when the
// engine applies it, a refresh or panel approval by the fingerprint of what the build showed, a rollback by its record.
async function refusal(env, request, gh, m, revision, {command, site, target, rec}) {
  if (!m) return ["Missing revision manifest", 503];
  // v22 (C32.A): a manifest without its revision, build time or site list is no evidence: refused, never a crash
  if (typeof m !== "object" || typeof m.revision !== "string" || typeof m.generated !== "string" || !Array.isArray(m.sites))
    return ["Unreadable revision manifest", 503];
  const age = Date.now() - Date.parse(m.generated);
  if (m.revision !== revision || !Number.isFinite(age) || age < -60000 || age > SNAPSHOT_MS)
    return ["Stale snapshot. Reload the page, or wait for the next build, before acting.", 409];
  if ((site && !m.sites.includes(site)) ||
      (["site","fix","panel","weekly","policy"].includes(command) && !(command === "policy" && target === "*") && !m.sites.includes(target.split(":")[0])) ||
      (command === "portfolio" && target !== "*")) return ["Unknown scope", 400];
  if (command === "revert-content" && (!site || !/^ta-[a-z0-9-]+$/.test(target) || m.rollbacks?.[target] !== site))
    return ["Missing or obsolete rollback record", 409];
  if (rec && ["refresh", "panel"].includes(command)) {
    const shown = command === "refresh" ? m.drafts : m.panels, key = command === "refresh" ? target : target.split(":")[0];
    if (!Object.hasOwn(shown || {}, key)) return [command === "refresh" ? "Draft no longer available" : "Proposal no longer available", 409];
    rec.fingerprint = shown[key];
  }
  // a build of a branch (a preview) is not main's history. v22 (C32.A): fails closed: only GitHub's own answer that the
  // build is main or behind it ("identical" / "ahead" of the build) lets a decision through; an unreadable or any other
  // answer refuses it (a pause never comes here)
  const compare = await gh(env, "/compare/" + revision + "...main").catch(() => null);
  if (!compare?.ok) return ["Cannot confirm this build is on main (GitHub " + (compare?.status || "unreachable") + "). Try again.", 503];
  const status = (await compare.json().catch(() => ({})))?.status;
  if (!["identical", "ahead"].includes(status))
    return ["This build is not from the main branch. Use the main dashboard.", 409];
  return null;
}

// The domains sites.yaml on main configures, or null when it cannot be read (v22 review: a failed read is no answer
// about the site, so the pause takes a domain-shaped name then; the engine ignores a domain it does not configure).
async function mainSites(env, gh) {
  const r = await gh(env, "/contents/sites.yaml?ref=main").catch(() => null);
  if (!r?.ok) return null;
  const doc = await r.json().catch(() => null);
  let text = "";
  try { text = new TextDecoder().decode(Uint8Array.from(atob(String(doc?.content || "").replace(/\n/g, "")), c => c.charCodeAt(0))); }
  catch { return null; }
  return [...text.matchAll(/^\s*-?\s*domain:\s*["']?([a-z0-9.-]+)["']?\s*$/gim)].map(x => x[1].toLowerCase());
}

export async function submit(env, request, gh, write, json, revision, inputs, rec = null) {
  const target = rec?.target || inputs.args || "", command = rec?.kind || inputs.command;
  const site = inputs.site || "", decision = rec?.decision || "";
  // the emergency stop: no build, commit or earlier operation may refuse it
  const pause = ["site", "portfolio"].includes(command) && decision === "pause";
  if (!/^[0-9a-f]{40}$/.test(revision || "")) {
    if (!pause) return json({error:"Reload a revisioned dashboard"}, 409);
    revision = "none";
  }
  const reply = (operation, replay = false) => {
    const recorded = !!operation.recorded;
    const error = ["unknown", "failed", "expired"].includes(operation.state) ? "Operation " + operation.state + ". Check the ledger before retrying." : "";
    if ((rec && !recorded) || (error && !recorded)) return json({error:error || "Decision still pending", operation}, 409);
    return json({ok:true, operation, replay, ...(rec ? {decision:{...rec, id:"d-"+operation.id.slice(0,32)}, run:error ? {error} : {requested:true}} : {})}, 202);
  };
  // An operation's id is <this attempt><what was asked>. The newest operation on the target is this same request when it
  // asked the same: anything else in between (a resume between two pauses) makes it a new one.
  const asked = (await hash([revision, command, site, target, decision, rec?.note || ""])).slice(0, 32);
  let last = await sql(env, "SELECT * FROM operations WHERE command=? AND site=? AND target=? ORDER BY created DESC, rowid DESC LIMIT 1",
    command, site, target).first();
  if (last?.id.slice(32) === asked) {
    last = await reconcile(last, env, gh);
    const age = Date.now() - Date.parse(last.created);
    const again = pause ? age > PAUSE_REPLAY_MS || (!last.recorded && last.state !== "requested")
      // it never started, was cancelled, or nobody can tell: the owner may ask again (nothing is sent again on its own)
      : !last.recorded && (["expired", "cancelled"].includes(last.state) || (last.state === "failed" && !last.run_id));
    if (!again) return reply(last, true);
  }
  const r = await env.ASSETS.fetch(new Request(new URL("/private/operations.json", request.url))).catch(() => null);
  const m = r?.ok ? await r.json().catch(() => null) : null;
  if (pause) {
    // v22 (C32.A): a site pause names a configured site: the build's list, else sites.yaml on main (read through GitHub,
    // which the pause needs anyway to be recorded); a name neither confirms is refused
    const sites = Array.isArray(m?.sites) ? m.sites : command === "site" && DOMAIN.test(target) ? await mainSites(env, gh) : [];
    // sites.yaml unreadable (rate limit, outage): a domain-shaped name is accepted; the engine pauses only what it
    // configures. "Unknown scope" only when a list was read and does not name it.
    const known = command === "portfolio" ? target === "*" : sites === null ? DOMAIN.test(target) : sites.includes(target);
    if (!known) return json({error:"Unknown scope"}, 400);
  } else {
    const why = await refusal(env, request, gh, m, revision, {command, site, target, rec});
    if (why) return json({error:why[0]}, why[1]);
  }
  const id = (await hash([asked, last?.id || ""])).slice(0, 32) + asked;
  // one unresolved operation per target and decision; a pause is its own resource, so nothing unresolved holds it back
  const resource = await hash([command, site, target, decision, ...(pause ? [id] : [])]);
  const activeRow = await sql(env,"SELECT * FROM operations WHERE resource=? AND state IN ('requested','queued','running','unknown')",resource).first();
  if (activeRow) await reconcile(activeRow,env,gh);
  const claim = await sql(env, "INSERT OR IGNORE INTO operations(id,created,revision,command,site,target,decision,state,resource) VALUES(?,?,?,?,?,?,?,'requested',?)",
    id, new Date().toISOString(), revision, command, site, target, decision, resource).run();
  if (!claim.meta.changes) {
    const same = await read(env,id);
    return same ? reply(same,true) : json({error:"An operation on this target is unresolved"},409);
  }
  const update = (state, run = null) => sql(env, "UPDATE operations SET state=?,run_id=? WHERE id=?",state,run,id).run();
  try {
    if (rec) {
      rec.id = "d-" + id.slice(0,32);
      rec.revision = revision;
      const err = await write(env, rec);
      if (err) {
        await update(err.refused ? "failed" : "unknown");      // a refusal saved nothing; anything else may have
        return json({error:err.error + (err.refused ? "" : ". Reconcile before retrying.")},502);
      }
      await sql(env,"UPDATE operations SET recorded=1 WHERE id=?",id).run();
    }
    const result = await gh(env, "/actions/workflows/aeo-autopilot.yml/dispatches", {
      method:"POST", headers:{"x-github-api-version":"2026-03-10"}, body:JSON.stringify({ref:"main",inputs})
    });
    const run = result.ok ? (await result.json()).workflow_run_id : null;
    if (Number.isSafeInteger(run) && run > 0) await update("queued",run);
    else await update(!result.ok && result.status < 500 ? "failed" : "unknown");
  } catch {
    await update("unknown");
  }
  return reply(await read(env,id));
}
