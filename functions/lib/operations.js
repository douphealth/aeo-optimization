// Only opaque identifiers and lifecycle metadata in D1. Never keep notes or JWTs here.
const hash = async value => [...new Uint8Array(await crypto.subtle.digest("SHA-256",
  new TextEncoder().encode(JSON.stringify(value))))].map(n => n.toString(16).padStart(2, "0")).join("");
const active = ["requested", "queued", "running", "unknown"];
const sql = (env, q, ...values) => env.AEO_OPS.prepare(q).bind(...values);
const read = (env, id) => sql(env, "SELECT * FROM operations WHERE id=?", id).first();

async function reconcile(row, env, gh) {
  if (!active.includes(row.state)) return row;
  let state = row.state, conclusion = null;
  if (row.run_id) {
    const response = await gh(env, "/actions/runs/" + row.run_id);
    if (!response.ok) return row;
    const run = await response.json();
    if (run.id !== row.run_id) return row;
    conclusion = run.conclusion || null;
    // Success confirms the workflow only. No inference about saves or live changes.
    state = run.status === "completed" ? (conclusion === "success" ? "finished" : "failed")
      : run.status === "in_progress" ? "running" : "queued";
  } else if (Date.now() - Date.parse(row.created) > 120000) state = "unknown";
  if (state !== row.state) {
    await sql(env, "UPDATE operations SET state=?, conclusion=? WHERE id=? AND state=?", state, conclusion, row.id, row.state).run();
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

export async function submit(env, request, gh, write, json, revision, inputs, rec = null) {
  if (!/^[0-9a-f]{40}$/.test(revision || "")) return json({error:"Reload a revisioned dashboard"}, 409);
  const target = rec?.target || inputs.args || "", command = rec?.kind || inputs.command;
  const site = inputs.site || "", decision = rec?.decision || "";
  const id = await hash([revision, command, site, target, decision, rec?.note || ""]);
  const reply = (operation, replay = false) => {
    const recorded = !!operation.recorded;
    const error = ["unknown", "failed", "blocked"].includes(operation.state) ? "Operation " + operation.state + ". Check the ledger before retrying." : "";
    if ((rec && !recorded) || (error && !recorded)) return json({error:error || "Decision still pending", operation}, 409);
    return json({ok:true, operation, replay, ...(rec ? {decision:{...rec, id:"d-"+id.slice(0,32)}, run:error ? {error} : {requested:true}} : {})}, 202);
  };
  const existing = await read(env, id);
  if (existing) return reply(await reconcile(existing, env, gh), true);
  const r = await env.ASSETS.fetch(new Request(new URL("/private/operations.json", request.url)));
  if (!r.ok) return json({error:"Missing revision manifest"}, 503);
  const m = await r.json();
  const age = Date.now() - Date.parse(m.generated);
  if (m.revision !== revision || !Number.isFinite(age) || age < -60000 || age > 48*3600000)
    return json({error:"Stale snapshot. Rebuild before acting."}, 409);
  if ((site && !m.sites.includes(site)) ||
      (["site","fix","panel","weekly","policy"].includes(command) && !(command === "policy" && target === "*") && !m.sites.includes(target.split(":")[0])) ||
      (command === "portfolio" && target !== "*")) return json({error:"Unknown scope"}, 400);
  if (command === "revert-content" && (!site || !/^ta-[a-z0-9-]+$/.test(target) || m.rollbacks?.[target] !== site))
    return json({error:"Missing or obsolete rollback record"}, 409);
  if (command === "refresh" && rec) {
    if (!Object.hasOwn(m.drafts, target)) return json({error:"Draft no longer available"}, 409);
    rec.fingerprint = m.drafts[target];
  }
  const head = await gh(env, "/git/ref/heads/main");
  if (!head.ok || (await head.json()).object?.sha !== revision)
    return json({error:"Main has changed. Refresh after the next build."}, 409);
  const resource = await hash([command, site, target]);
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
        await update("unknown");
        return json({error:err + ". Reconcile before retrying."},502);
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
