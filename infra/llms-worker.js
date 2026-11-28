// Optional Cloudflare Worker: serves the engine's generated llms.txt / llms-full.txt for each
// portfolio site, so the files answer engines read stay current with every Friday regeneration.
//
// Route it per site:   <domain>/llms.txt*   and   <domain>/llms-full.txt*
// If the generated file is missing (or GitHub is down) the request falls through to the origin,
// so the site's own llms.txt keeps working. Nothing here needs a secret.
const REPO = "douphealth/aeo-optimization";
const BRANCH = "main";
const FILES = new Set(["/llms.txt", "/llms-full.txt"]);

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    if (!FILES.has(url.pathname) || !["GET", "HEAD"].includes(request.method)) {
      return fetch(request);
    }
    const host = url.hostname.replace(/^www\./, "");
    const source = `https://raw.githubusercontent.com/${REPO}/${BRANCH}/generated/${host}${url.pathname}`;
    const cache = caches.default;
    const key = new Request(source);
    let res = await cache.match(key);
    if (!res) {
      const upstream = await fetch(source, { cf: { cacheTtl: 3600 } });
      if (!upstream.ok) return fetch(request);
      res = new Response(upstream.body, {
        headers: {
          "content-type": "text/plain; charset=utf-8",
          "cache-control": "public, max-age=3600",
          "x-generated-by": "aeo-engine",
        },
      });
      ctx.waitUntil(cache.put(key, res.clone()));
    }
    return request.method === "HEAD" ? new Response(null, { headers: res.headers }) : res;
  },
};
