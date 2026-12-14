// Hourly wake-up for the AEO autopilot. GitHub's own schedule fired about once a day (measured Nov 28-Dec 3 2026),
// so this Cloudflare Worker cron dispatches the workflow with wake=true and slot=auto. The workflow's gate treats it
// like a scheduled run (it yields to any run in progress or waiting), and `--slot auto` decides from today's run
// records whether anything is due; a wake-up with nothing due exits in seconds.
//
// Deployed by infra/setup_remote.py with two settings: GITHUB_TOKEN (secret: a fine-grained token for this one
// repository with Actions: Read and write) and GITHUB_REPO ("owner/name"). It has no fetch handler, so it has no
// public address that could start runs.

export const WORKFLOW = "aeo-autopilot.yml";

export async function wake(env, fetcher = fetch) {
  const repo = env.GITHUB_REPO;
  if (!env.GITHUB_TOKEN || !/^[\w.-]+\/[\w.-]+$/.test(repo || "")) {
    throw new Error("wake-up not configured: GITHUB_TOKEN or GITHUB_REPO missing");
  }
  const r = await fetcher(`https://api.github.com/repos/${repo}/actions/workflows/${WORKFLOW}/dispatches`, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2026-03-10",
      "User-Agent": "aeo-autopilot-wake",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ ref: "main", inputs: { command: "autopilot", slot: "auto", wake: "true" } }),
  });
  if (r.status !== 200 && r.status !== 204) {
    // the status only: GitHub's error body never carries the token, but there is no need to log it either
    throw new Error(`workflow dispatch refused: HTTP ${r.status}`);
  }
  return r.status;
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(wake(env));
  },
};
