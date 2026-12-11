// The dashboard's private detail (dist/private/*.json, aeo/site.py with `dashboard: {public: summary}`) is never served
// directly: only GET /api/detail returns it, after the Cloudflare Access check (functions/api/[[path]].js).
export async function onRequest() {
  return new Response(JSON.stringify({ error: "not found" }), {
    status: 404, headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store", "x-robots-tag": "noindex" },
  });
}
