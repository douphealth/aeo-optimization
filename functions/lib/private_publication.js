// An opt-in private deployment has no operational assets on Pages. It reads only
// immutable, manifest-listed detail objects from a server-side R2 binding.
const MODE = "private-bound";
const RELEASE = /^[0-9a-f]{32}$/;
const HEX = /^[0-9a-f]{64}$/;
const MAX_DETAIL = 20 * 1024 * 1024;
const MAX_MANIFEST = 2 * 1024 * 1024;
const FILES = new Set(["data.json", "pages.json", "index.json", "more.json"]);
const SITE_FILE = /^(?:sites\/|growth-)[a-z0-9][a-z0-9.-]*\.[a-z]{2,}\.json$/;

export function privatePublication(env) {
  const mode = String(env.AEO_PUBLICATION_MODE || "").trim();
  return Boolean(mode && mode !== "legacy");
}

export function detailAllowed(file) {
  return FILES.has(file) || SITE_FILE.test(file);
}

export async function readPrivateDetail(env, file) {
  const release = String(env.AEO_PRIVATE_RELEASE || "");
  if (String(env.AEO_PUBLICATION_MODE || "").trim() !== MODE || !RELEASE.test(release) ||
      typeof env.AEO_PRIVATE?.get !== "function") return { status: 503, error: "Private publication is not configured" };
  if (!detailAllowed(file)) return { status: 404, error: "Detail not found" };
  const prefix = "aeo-snapshots/" + release + "/";
  try {
    const marker = await env.AEO_PRIVATE.get(prefix + "manifest.json");
    if (!marker || !Number.isInteger(marker.size) || marker.size <= 0 || marker.size > MAX_MANIFEST) {
      return { status: 503, error: "Private release manifest is unavailable" };
    }
    const manifest = JSON.parse(await marker.text());
    if (manifest.schema !== "aeo-private-publication/1" || manifest.release !== release ||
        !manifest.dashboard || typeof manifest.dashboard !== "object" || Array.isArray(manifest.dashboard)) {
      return { status: 503, error: "Private release manifest does not match" };
    }
    if (!Object.hasOwn(manifest.dashboard, file)) return { status: 404, error: "Detail not found" };
    const f = manifest.dashboard[file];
    if (!f || !Number.isInteger(f.size) || f.size <= 0 || f.size > MAX_DETAIL || !HEX.test(f.sha256 || "")) {
      return { status: 503, error: "Private detail manifest entry is invalid" };
    }
    const object = await env.AEO_PRIVATE.get(prefix + "dashboard/" + file);
    if (!object || object.size !== f.size || !object.body ||
        object.customMetadata?.sha256 !== f.sha256) {
      return { status: 503, error: "Private detail object does not match the release" };
    }
    return { status: 200, body: object.body };
  } catch {
    return { status: 503, error: "Private publication is unavailable" };
  }
}