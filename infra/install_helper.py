"""Install the AEO engine helper on the portfolio's WordPress sites (run by the owner).

The helper (infra/wordpress/aeo-engine-helper.php) lets the engine save markup and link fixes without moving a
post's modified date, write the Yoast or Rank Math SEO title, description and noindex field over REST, and (version
4) answer 301 for the address of a post the engine merged into another one (aeo/modules/consolidate.py), only once
that address has no published post. Its header says exactly what it does; it adds nothing else.

    .venv\\Scripts\\python.exe infra\\install_helper.py --wordpress-file logins.tsv              # every WordPress site
    .venv\\Scripts\\python.exe infra\\install_helper.py --wordpress-file logins.tsv --site frenchyfab.com
    .venv\\Scripts\\python.exe infra\\install_helper.py --wordpress-file logins.tsv --dry-run    # look, change nothing

Logins: the same table infra/setup_secrets.py --wordpress-file reads (Website, Username and Rest API columns; a
wp-admin password column is never read). A site missing from the file uses its WP_AUTH_<DOMAIN> environment
variable when that is set. No login value is ever printed.

Per site:
1. GET /wp-json/aeo/v1/ping. When the helper already answers, at this file's version, with every feature, nothing
   is done.
2. When the Code Snippets plugin's REST API (/wp-json/code-snippets/v1/snippets) answers this login (Code Snippets
   lets Administrators only), the helper is saved as a snippet named "AEO engine helper" that runs everywhere (an
   older copy of that snippet is updated), activated (Code Snippets checks the code before it switches it on), and
   checked through the ping. If the ping then fails with a server error or no answer, the snippet is switched off
   again at once.
3. Otherwise it prints the manual steps: copy the file into wp-content/mu-plugins/ (replacing an older copy).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "infra"))
from aeo.config import load  # noqa: E402
from aeo.http import BROWSER  # noqa: E402
from aeo.wp import HELPER_FEATURES, auth_for, nocache  # noqa: E402
from setup_secrets import read_wp_file, wp_name  # noqa: E402

HELPER_FILE = ROOT / "infra" / "wordpress" / "aeo-engine-helper.php"
# the version this file defines; a site answering an older one gets the new code
HELPER_VERSION = int(re.search(r"define\('AEO_ENGINE_HELPER_VERSION',\s*(\d+)\)", HELPER_FILE.read_text(encoding="utf-8")).group(1))
SNIPPET_NAME = "AEO engine helper"
SNIPPET_DESC = ("Lets the AEO engine save markup and link fixes without moving modified dates, write SEO titles, "
                "descriptions and noindex over REST, and send the addresses of merged posts to the post they were merged "
                "into (301, only while the old address answers 404). "
                "Source: infra/wordpress/aeo-engine-helper.php in douphealth/aeo-optimization.")
DONE = ("present", "installed", "would install", "inspected", "probed", "isolated", "reactivated")


def snippet_code(text: str | None = None) -> str:
    """The helper as Code Snippets stores it: PHP without the opening <?php tag."""
    text = HELPER_FILE.read_text(encoding="utf-8") if text is None else text
    return re.sub(r"^\s*<\?php\s*", "", text, count=1).rstrip() + "\n"


def session_for(auth: tuple[str, str]) -> requests.Session:
    s = requests.Session()
    s.auth = auth
    s.headers.update({"User-Agent": BROWSER})
    return s


def read_logins(path: str, domains: list[str]) -> tuple[dict[str, tuple[str, str]], list[str]]:
    """domain -> (user, application password) from the credentials table, plus setup_secrets' notes on rows not used."""
    found, notes = read_wp_file(path, domains)
    out = {}
    for d in domains:
        user, _, password = found.get(wp_name(d), "").partition(":")
        if user and password:
            out[d] = (user, password)
    return out, notes


def _json(resp: requests.Response):
    try:
        return resp.json()
    except ValueError:
        return None


def _why(resp: requests.Response) -> str:
    """HTTP status plus WordPress's error code, never the body (it can echo the request)."""
    data = _json(resp)
    code = data.get("code") if isinstance(data, dict) else None
    return f"HTTP {resp.status_code}" + (f", {code}" if isinstance(code, str) else "")


def ping(s: requests.Session, domain: str) -> tuple[int, dict]:
    """(HTTP status, the helper's answer or {}); status 0 when the site did not answer."""
    try:
        r = s.get(f"https://{domain}/wp-json/aeo/v1/ping", params=nocache(), timeout=30)   # past page caches
    except requests.RequestException:
        return 0, {}
    data = _json(r) if r.status_code == 200 else None
    return r.status_code, data if isinstance(data, dict) else {}


def complete(data: dict) -> bool:
    """The helper answers, at this file's version or later, with every feature."""
    return isinstance(data.get("version"), int) and data["version"] >= HELPER_VERSION and HELPER_FEATURES <= set(data.get("features") or [])


def older(data: dict) -> int | None:
    """The version an older copy of the helper answers with, else None."""
    v = data.get("version")
    return v if isinstance(v, int) and v < HELPER_VERSION else None


def switch_off(s: requests.Session, api: str, sid) -> bool:
    """Deactivate the snippet. Code Snippets answers 200 with an empty body ({}): the status is the answer."""
    try:
        return s.post(f"{api}/{sid}/deactivate", timeout=60).status_code == 200
    except requests.RequestException:
        return False


def snippet_state(s: requests.Session, api: str, sid) -> str:
    """What Code Snippets says about the snippet when it is on but the helper does not answer: active, scope,
    priority, network flags and any error it recorded while running it. Never the code."""
    try:
        r = s.get(f"{api}/{sid}", params=nocache(), timeout=30)
    except requests.RequestException as exc:
        return f"snippet {sid} could not be read back ({type(exc).__name__})"
    data = _json(r) if r.status_code == 200 else None
    if not isinstance(data, dict):
        return f"snippet {sid} could not be read back ({_why(r)})"
    keys = ("active", "scope", "priority", "network", "shared_network", "code_error")
    return f"snippet {sid} as Code Snippets reports it: " + ", ".join(f"{k}={data.get(k)!r}" for k in keys if k in data)


# Plugins that can stop a snippet's REST route from loading (request filters, REST restrictions, plugin loaders,
# other code runners). The log of a public repository is public, so the inspection prints names only, never
# versions, and only these; the rest are counted.
SUSPECT = re.compile(r"rest|api|secur|firewall|harden|hide|disable|perfmatters|optimi|speed|cache|organizer|freesoul|"
                     r"load|asset|unload|debloat|snippet|wpcode|header|hermes|mcp|backwpup|clean", re.I)
ROUTE_NS = re.compile(r"register_rest_route\(\s*['\"]([^'\"]+)['\"]")


def _get(s: requests.Session, url: str, **params):
    try:
        r = s.get(url, params={**params, **nocache()}, timeout=60)
    except requests.RequestException as exc:
        return None, type(exc).__name__
    data = _json(r) if r.status_code == 200 else None
    return data, (None if data is not None else _why(r))


HTML_ID = re.compile(r"""\bid=\\?["']([A-Za-z][\w-]{7,})""")


def front_end_markers(s: requests.Session, domain: str, snippets: list) -> str:
    """Do snippets run on the front end at all? Counts the active global/front-end snippets whose HTML id attributes
    (e.g. <style id="...">) appear on the home page or the newest post. Prints counts only, never the ids."""
    want = {sn.get("id"): set(HTML_ID.findall(str(sn.get("code") or ""))) for sn in snippets
            if sn.get("scope") in ("global", "front-end")}
    want = {k: v for k, v in want.items() if v}
    if not want:
        return "front-end check: no active snippet prints an HTML id"
    urls = [f"https://{domain}/"]
    newest, _ = _get(s, f"https://{domain}/wp-json/wp/v2/posts", per_page=1, _fields="link")
    if isinstance(newest, list) and newest and isinstance(newest[0], dict) and newest[0].get("link"):
        urls.append(newest[0]["link"])
    html = ""
    for u in urls:
        try:   # an application password does not log the session in on the front end, so this is the public page
            r = s.get(u, params=nocache(), timeout=60)
            html += r.text if r.status_code == 200 else ""
        except requests.RequestException:
            pass
    if not html:
        return "front-end check: pages not readable from here"
    shown = sum(1 for ids in want.values() if any(i in html for i in ids))
    return f"front-end check: {shown} of {len(want)} snippets that print an HTML id show on the home page or newest post"


def status_path(domain: str) -> Path:
    from aeo import store
    return store.data("helper", f"{domain}-status.json")


PROBE_TTL_DAYS = 14     # a probe older than this no longer names the root cause: dispatch `aeo helper probe` again


def _days_between(a: str, b: str) -> int:
    """Days from a to b (ISO dates); a missing or unreadable date counts as too old."""
    from datetime import date
    try:
        return (date.fromisoformat(b[:10]) - date.fromisoformat(a[:10])).days
    except ValueError:
        return 10 ** 6


def record_status(domain: str, fields: dict, day: str) -> dict:
    """Merge `fields` into data/helper/<domain>-status.json (v17, C26.D): names, ids and counts only, never code,
    versions, secrets or login values. A probe result is kept across inspections (it is the root cause) for
    PROBE_TTL_DAYS, and dropped at once when the helper answers: a fixed safe mode is never blamed again."""
    p = status_path(domain)
    try:
        doc = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, ValueError):
        doc = {}
    doc = doc if isinstance(doc, dict) else {}
    doc.update(fields, domain=domain, updated=day)
    probe = doc.get("probe") if isinstance(doc.get("probe"), dict) else {}
    if probe and (doc.get("helper_answers") or _days_between(str(probe.get("day") or ""), day) > PROBE_TTL_DAYS):
        doc.pop("probe", None)
    doc["root_cause"] = root_cause(doc)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return doc


def root_cause(doc: dict) -> str:
    """The one line the owner reads about the helper on this site."""
    if doc.get("helper_answers"):
        return "the AEO helper answers"
    probe = doc.get("probe") or {}
    snips = doc.get("snippets") or {}
    if probe.get("result") == "no_snippets_run":
        own = doc.get("site_snippets_not_running") or []
        return (f"Code Snippets executes no snippets on {doc.get('domain')} (CODE_SNIPPETS_SAFE_MODE in wp-config.php or "
                f"a code_snippets/execute_snippets filter is on): the AEO helper and the site's own "
                f"{snips.get('active', '?')} active snippets do not run"
                + (f" (including {', '.join(own)})" if own else "")
                + "; snippet-based noindex, redirects and dates are not served. Upgrading the helper cannot fix this: "
                  "switch safe mode off or remove the filter, then dispatch `aeo helper inspect`")
    if probe.get("result") == "snippets_run":
        return "Code Snippets runs snippets here, but the helper's route does not load: something stops the helper itself"
    if doc.get("aeo_v1") == "missing":
        return (f"the helper's REST route aeo/v1 does not load (ping HTTP {doc.get('ping')}); "
                "dispatch `aeo helper probe` to see whether Code Snippets runs any snippet")
    return str(doc.get("summary") or "helper state unknown")


def inspect_site(domain: str, s: requests.Session, say=print, record: bool = False, day: str = "") -> str:
    """Read only: why an active helper snippet may not run. Prints the ping, the REST namespaces that load for this
    login, the plugins that can block a route (names, authors and descriptions only), whether WPCode exposes a REST
    route, and each active snippet with the REST namespaces its code registers and whether those load. Never prints
    code, versions or login values. With `record`, writes the result to data/helper/<domain>-status.json."""
    base = f"https://{domain}/wp-json"
    st: dict = {}
    status, data = ping(s, domain)
    st.update(ping=status, helper_answers=complete(data))
    say(f"{domain}: ping HTTP {status}" + (f", helper version {data.get('version')}" if data else ""))
    index, why = _get(s, f"{base}/")
    live = set(index.get("namespaces") or []) if isinstance(index, dict) else set()
    st.update(rest_namespaces=len(live), aeo_v1="loads" if "aeo/v1" in live else "missing",
              wpcode_rest=sorted(n for n in live if "wpcode" in n.lower()))
    say(f"  REST index for this login: {len(live)} namespaces" + ("" if live else f" ({why})")
        + f"; aeo/v1 {'loads' if 'aeo/v1' in live else 'missing'}")
    say(f"  WPCode REST route: {', '.join(st['wpcode_rest']) or 'none in the index'}")
    plugins, why = _get(s, f"{base}/wp/v2/plugins", status="active", context="edit")
    if isinstance(plugins, list):
        rows = [p for p in plugins if isinstance(p, dict)]
        names = sorted({str(p.get("name") or p.get("plugin") or "?") for p in rows})
        flagged = [p for p in rows if SUSPECT.search(str(p.get("name") or p.get("plugin") or ""))]
        st["plugins_active"] = len(names)
        st["plugins_flagged"] = [{"name": str(p.get("name") or p.get("plugin") or "?"),
                                  "author": re.sub(r"<[^>]+>", "", str(p.get("author") or ""))[:80],
                                  "description": re.sub(r"<[^>]+>", "", str((p.get("description") or {}).get("raw")
                                                        if isinstance(p.get("description"), dict) else p.get("description") or ""))[:200]}
                                 for p in sorted(flagged, key=lambda x: str(x.get("name") or ""))]
        say(f"  {len(names)} active plugins; can affect REST or loading: {', '.join(x['name'] for x in st['plugins_flagged']) or 'none'}")
        for x in st["plugins_flagged"]:
            say(f"    - {x['name']} (by {x['author'] or '?'}): {x['description'] or 'no description'}")
    else:
        say(f"  active plugins not readable ({why})")
    snippets, why = _get(s, f"{base}/code-snippets/v1/snippets")
    if not isinstance(snippets, list):
        say(f"  Code Snippets not readable ({why})")
        st["snippets"] = {"readable": False}
        if record:
            record_status(domain, st, day)
        return "inspected"
    on = [sn for sn in snippets if isinstance(sn, dict) and sn.get("active")]
    st["snippets"] = {"active": len(on), "total": len(snippets)}
    say(f"  {len(on)} active snippets of {len(snippets)}")
    fe = front_end_markers(s, domain, on)
    st["front_end"] = fe
    say("  " + fe)
    missing = []
    for sn in sorted(on, key=lambda x: (x.get("priority") or 10, x.get("id") or 0)):
        spaces = sorted(set(ROUTE_NS.findall(str(sn.get("code") or ""))))
        loads = ", ".join(f"{n} {'loads' if n in live else 'missing'}" for n in spaces)
        if [n for n in spaces if n not in live]:
            missing.append({"id": sn.get("id"), "name": str(sn.get("name") or "")[:80], "scope": sn.get("scope"),
                            "routes_missing": [n for n in spaces if n not in live]})
        say(f"  - {sn.get('id')} '{sn.get('name')}' scope={sn.get('scope')} priority={sn.get('priority')}"
            + (f"; routes: {loads}" if loads else "") + (f"; error {sn.get('code_error')!r}" if sn.get("code_error") else ""))
    st["snippets_routes_missing"] = missing
    if record:
        record_status(domain, st, day)
    return "inspected"


PROBE_NAME = "AEO engine probe (removed automatically)"
PROBE_CODE = "/* AEO engine probe: does nothing; Code Snippets switches a single-use snippet off once it has run it */"


def probe_site(domain: str, s: requests.Session, say=print, record: bool = False, day: str = "") -> str:
    """Does Code Snippets run snippets on this site at all? Adds an empty single-use snippet, makes one request, and
    reads whether Code Snippets switched it off (it does that just before running a single-use snippet). The probe
    is always deleted again. Only for a site whose active helper does not answer."""
    status, data = ping(s, domain)
    if complete(data):
        say(f"{domain}: the helper answers; no probe needed")
        return "probed"
    api = f"https://{domain}/wp-json/code-snippets/v1/snippets"
    listed, why = _get(s, api)
    if not isinstance(listed, list):
        say(f"{domain}: Code Snippets not readable ({why}); no probe")
        return "failed"
    for old in listed:   # a probe left behind by an interrupted run
        if isinstance(old, dict) and old.get("name") == PROBE_NAME:
            s.delete(f"{api}/{old.get('id')}", timeout=60)
    active = sum(1 for sn in listed if isinstance(sn, dict) and sn.get("active") and sn.get("name") != PROBE_NAME)
    r = s.post(api, json={"name": PROBE_NAME, "code": PROBE_CODE, "scope": "single-use", "active": False}, timeout=60)
    sid = (_json(r) or {}).get("id") if r.status_code in (200, 201) else None
    if not sid:
        say(f"{domain}: could not add the probe ({_why(r)})")
        return "failed"
    try:
        s.post(f"{api}/{sid}/activate", timeout=60)
        s.get(f"https://{domain}/wp-json/", params=nocache(), timeout=60)   # any request runs the active snippets
        state, why = _get(s, f"{api}/{sid}")
    finally:
        gone = s.delete(f"{api}/{sid}", timeout=60).status_code in (200, 204)
    tail = "" if gone else f"; delete snippet '{PROBE_NAME}' by hand"
    if not isinstance(state, dict):
        say(f"{domain}: probe state not readable ({why}){tail}")
        return "failed"
    if record:
        record_status(domain, {"probe": {"day": day, "result": "no_snippets_run" if state.get("active") else "snippets_run"},
                               "snippets": {"active": active, **{k: v for k, v in ({"total": len(listed)}).items()}}}, day)
    if state.get("active"):
        say(f"{domain}: Code Snippets runs no snippets here: an empty one-time probe was never run. Its safe mode "
            f"(CODE_SNIPPETS_SAFE_MODE in wp-config.php) or a code_snippets/execute_snippets filter is on, so none of "
            f"the {active} active snippets run, the helper included{tail}")
    else:
        say(f"{domain}: Code Snippets runs snippets (the empty one-time probe ran); something stops the helper itself{tail}")
    return "probed"


CS_PLUGIN = "code-snippets/code-snippets"   # the REST id of the Code Snippets plugin (folder/file without .php)


def rest_ok(s: requests.Session, domain: str) -> bool:
    """The REST API still answers: the index and the newest post (front-end pages may sit behind a bot check)."""
    try:
        return all(s.get(f"https://{domain}/wp-json/{p}", params=nocache(), timeout=60).status_code == 200
                   for p in ("", "wp/v2/posts?per_page=1"))
    except requests.RequestException:
        return False


def ensure_code_snippets(domain: str, s: requests.Session, say=print) -> bool:
    """Install (from WordPress.org) and activate the Code Snippets plugin on a site that lacks it, then check the
    REST API still answers; when it does not, switch the plugin off again. Only with --with-code-snippets."""
    api = f"https://{domain}/wp-json/wp/v2/plugins"
    try:
        r = s.get(f"{api}/{CS_PLUGIN}", params=nocache(), timeout=60)
        if r.status_code == 200 and (_json(r) or {}).get("status") == "active":
            return True
        if not rest_ok(s, domain):
            say(f"{domain}: the REST API does not answer cleanly now; Code Snippets not installed")
            return False
        if r.status_code == 200:
            r = s.post(f"{api}/{CS_PLUGIN}", json={"status": "active"}, timeout=180)
        elif r.status_code == 404:
            r = s.post(api, json={"slug": "code-snippets", "status": "active"}, timeout=300)
        else:
            say(f"{domain}: cannot read the plugin list ({_why(r)}); Code Snippets not installed")
            return False
        if r.status_code not in (200, 201) or (_json(r) or {}).get("status") != "active":
            say(f"{domain}: Code Snippets could not be installed or activated ({_why(r)})")
            return False
        if not rest_ok(s, domain):
            s.post(f"{api}/{CS_PLUGIN}", json={"status": "inactive"}, timeout=180)
            say(f"{domain}: the REST API stopped answering after Code Snippets was activated; switched it off again")
            return False
        say(f"{domain}: installed and activated the Code Snippets plugin from WordPress.org")
        # A Code Snippets that was off may still hold snippets flagged active: switching the plugin on starts them all.
        # They did not run before, so switch them off at once (listed in data/helper/ for --reactivate).
        if isolate_helper(domain, s, dt.date.today().isoformat(), say, need_helper=False) != "isolated":
            s.post(f"{api}/{CS_PLUGIN}", json={"status": "inactive"}, timeout=180)
            say(f"{domain}: old snippets stored as active could not all be switched off; Code Snippets switched off again")
            return False
    except requests.RequestException as exc:
        say(f"{domain}: Code Snippets install stopped by a network error ({type(exc).__name__})")
        return False
    return True


def record_path(domain: str) -> Path:
    return ROOT / "data" / "helper" / f"{domain}-snippets-switched-off.json"


def isolate_helper(domain: str, s: requests.Session, day: str, say=print, need_helper: bool = True) -> str:
    """Switch off every active snippet except the helper. For a site where Code Snippets was off and switching it on
    for the helper also started the snippets stored there as active: this puts the site back to what it served
    before, helper aside. The switched-off snippets are written to data/helper/ first, for --reactivate."""
    api = f"https://{domain}/wp-json/code-snippets/v1/snippets"
    r = s.get(api, params=nocache(), timeout=60)
    snippets = _json(r) if r.status_code == 200 else None
    if not isinstance(snippets, list):
        say(f"{domain}: cannot list the snippets ({_why(r)}); nothing switched off")
        return "failed"
    others = [x for x in snippets if isinstance(x, dict) and x.get("active") and x.get("name") != SNIPPET_NAME]
    if not others:
        say(f"{domain}: no other snippet is active")
        return "isolated" if not need_helper or complete(ping(s, domain)[1]) else "failed"
    path = record_path(domain)
    rec = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"domain": domain, "snippets": []}
    known = {x["id"] for x in rec["snippets"]}
    rec["snippets"] += [{"id": x.get("id"), "name": x.get("name"), "scope": x.get("scope"), "priority": x.get("priority"),
                         "switched_off": day} for x in others if x.get("id") not in known]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rec, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")   # before any change
    failed = [x.get("id") for x in others if not switch_off(s, api, x.get("id"))]
    after = _json(s.get(api, params=nocache(), timeout=60))
    still = [x.get("id") for x in after if isinstance(x, dict) and x.get("active") and x.get("name") != SNIPPET_NAME] \
        if isinstance(after, list) else failed
    helper_ok = complete(ping(s, domain)[1]) if need_helper else True
    say(f"{domain}: switched off {len(others) - len(still)} of {len(others)} other active snippets"
        + (f"; still active: {', '.join(map(str, still))}" if still else "")
        + (f"; helper {'answers' if helper_ok else 'does NOT answer'}" if need_helper else "")
        + f"; list in data/helper/{path.name}")
    return "isolated" if not still and helper_ok else "failed"


def reactivate(domain: str, s: requests.Session, ids: list[str], say=print) -> str:
    """Switch the named snippets back on (ids from the data/helper/ record), then check the REST API still answers."""
    api = f"https://{domain}/wp-json/code-snippets/v1/snippets"
    done = [i for i in ids if s.post(f"{api}/{i}/activate", timeout=60).status_code == 200]
    ok = rest_ok(s, domain)
    say(f"{domain}: switched on {len(done)} of {len(ids)} snippets; REST API {'answers' if ok else 'does NOT answer'}")
    return "reactivated" if len(done) == len(ids) and ok else "failed"


def replace_old(domain: str, version: int, say=print) -> None:
    say(f"{domain}: another copy of the helper (version {version}, older than this file's {HELPER_VERSION}) loads first, "
        "most likely wp-content/mu-plugins/aeo-engine-helper.php: replace that file with the new one")


def manual(domain: str, say=print) -> None:
    say(f"  Manual install for {domain}:\n"
        f"    1. Copy {HELPER_FILE.relative_to(ROOT).as_posix()} into wp-content/mu-plugins/ on the server (SFTP or the host's\n"
        f"       file manager; create the mu-plugins folder if it is missing; the file goes directly in it, not in a subfolder;\n"
        f"       an older copy there is replaced).\n"
        f"    2. Must-use plugins load by themselves: there is nothing to activate.\n"
        f"    3. Check: python infra/install_helper.py --site {domain} --dry-run reports that the helper answers.")


def install_site(domain: str, s: requests.Session, code: str, dry_run: bool = False, say=print) -> str:
    """One site: "present", "installed", "would install", "manual" (printed the manual steps) or "failed"."""
    status, data = ping(s, domain)
    if complete(data):
        say(f"{domain}: the helper answers (version {data['version']}, SEO plugin {data.get('seo_plugin', 'none')}); nothing to do")
        return "present"
    old = older(data)
    seen = (f"the helper answers version {old}, older than this file's {HELPER_VERSION}" if old is not None
            else f"helper not answering (ping HTTP {status})")
    api = f"https://{domain}/wp-json/code-snippets/v1/snippets"
    try:
        r = s.get(api, timeout=30)
    except requests.RequestException as exc:
        say(f"{domain}: {seen}; Code Snippets not reachable ({type(exc).__name__})")
        manual(domain, say)
        return "manual"
    snippets = _json(r) if r.status_code == 200 else None
    if not isinstance(snippets, list):
        why = {401: "this login was rejected", 403: "this login may not manage snippets (Code Snippets lets Administrators only)",
               404: "the Code Snippets plugin (or its REST API) is not installed"}.get(r.status_code, _why(r))
        say(f"{domain}: {seen}; Code Snippets: {why}")
        manual(domain, say)
        return "manual"
    mine = next((x for x in snippets if isinstance(x, dict) and x.get("name") == SNIPPET_NAME), None)
    same = bool(mine) and (mine.get("code") or "").strip() == code.strip()
    if old is not None and (mine is None or same):
        # an older copy answers and it is not (or no longer) this snippet: a snippet would load after it and do nothing
        replace_old(domain, old, say)
        manual(domain, say)
        return "manual"
    if mine and same and mine.get("active"):
        say(f"{domain}: snippet {mine.get('id')} is active with this code, but the ping answers HTTP {status}: open "
            "Snippets in wp-admin for an error, clear any page cache for /wp-json/, or use the manual steps")
        say("  " + snippet_state(s, api, mine.get("id")))
        manual(domain, say)
        return "failed"
    if dry_run:
        say(f"{domain}: {seen}; would {'update and activate' if mine else 'create and activate'} "
            f'the Code Snippets snippet "{SNIPPET_NAME}", then check the ping')
        return "would install"
    if mine is None:
        r = s.post(api, json={"name": SNIPPET_NAME, "desc": SNIPPET_DESC, "code": code, "scope": "global", "active": False}, timeout=60)
        made = _json(r) if r.status_code in (200, 201) else None
        sid = made.get("id") if isinstance(made, dict) else None
        if not sid:
            say(f"{domain}: Code Snippets did not create the snippet ({_why(r)})")
            manual(domain, say)
            return "failed"
    else:
        sid = mine.get("id")
        if not same:
            if mine.get("active"):   # never run half-updated code: switch it off, update, then let activation check it
                s.post(f"{api}/{sid}/deactivate", timeout=60)
            r = s.post(f"{api}/{sid}", json={"code": code, "scope": "global", "desc": SNIPPET_DESC}, timeout=60)
            if r.status_code != 200:
                say(f"{domain}: Code Snippets did not update snippet {sid} ({_why(r)}); it is switched off")
                manual(domain, say)
                return "failed"
    # Code Snippets answers a successful activation with HTTP 200 and an empty body ({}: its Snippet object does not
    # serialize) and a failed one with an error status. Whatever the answer, the ping decides, so a snippet that broke
    # the site is always switched off again, even when the activation request itself got no answer.
    try:
        r = s.post(f"{api}/{sid}/activate", timeout=60)
    except requests.RequestException:
        r = None
    status, data = ping(s, domain)
    if complete(data):
        say(f"{domain}: installed as Code Snippets snippet {sid}; the helper answers (features {', '.join(sorted(data['features']))}, "
            f"SEO plugin {data.get('seo_plugin', 'none')})")
        return "installed"
    if status == 0 or status >= 500:
        off = switch_off(s, api, sid)
        say(f"{domain}: after activation the ping answered {f'HTTP {status}' if status else 'nothing'}; "
            + (f"snippet {sid} was switched off again" if off else
               f"snippet {sid} could NOT be switched off: deactivate it in wp-admin > Snippets now"))
        manual(domain, say)
        return "failed"
    if r is not None and r.status_code != 200:
        say(f"{domain}: Code Snippets did not activate snippet {sid} ({_why(r)}); it stays off")
        manual(domain, say)
        return "failed"
    if older(data) is not None:
        replace_old(domain, older(data), say)
        manual(domain, say)
        return "failed"
    say(f"{domain}: snippet {sid} is {'active' if r is not None else 'probably active (the activation got no answer)'} but the "
        f"ping answers HTTP {status}: clear any page cache for /wp-json/ and run this again, or use the manual steps")
    say("  " + snippet_state(s, api, sid))
    manual(domain, say)
    return "failed"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--wordpress-file", metavar="PATH",
                    help="the WordPress logins table (columns e.g. Website, Username, Rest API); any login-password column is never read")
    ap.add_argument("--site", action="append", metavar="DOMAIN", help="only this site (repeat for more)")
    ap.add_argument("--dry-run", action="store_true", help="look only: ask the helper and Code Snippets, change nothing")
    ap.add_argument("--inspect", action="store_true",
                    help="read only: why an active helper snippet does not run (REST namespaces, plugins, snippets)")
    ap.add_argument("--probe", action="store_true",
                    help="where the helper does not answer: does Code Snippets run snippets at all (a removed empty probe)")
    ap.add_argument("--with-code-snippets", action="store_true",
                    help="where Code Snippets is missing, install and activate it from WordPress.org first")
    ap.add_argument("--isolate", action="store_true",
                    help="one site only: switch off every active snippet except the helper (listed in data/helper/ first)")
    ap.add_argument("--reactivate", metavar="IDS", help="one site only: switch these snippet ids back on (comma-separated)")
    args = ap.parse_args(argv)
    if (args.isolate or args.reactivate) and len(args.site or []) != 1:
        print("--isolate and --reactivate act on exactly one --site")
        return 2
    cfg = load(ROOT / "sites.yaml")
    every = [s.domain for s in cfg.sites if s.wordpress]
    domains = every
    if args.site:
        wanted = [d.lower().strip().removeprefix("www.") for d in args.site]
        unknown = [d for d in wanted if d not in every]
        if unknown:
            print(f"not a WordPress site in sites.yaml: {', '.join(unknown)}")
            return 2
        domains = [d for d in every if d in wanted]
    logins: dict[str, tuple[str, str]] = {}
    if args.wordpress_file:
        try:
            logins, notes = read_logins(args.wordpress_file, every)
        except OSError as exc:
            print(f"cannot read {args.wordpress_file}: {type(exc).__name__}")
            return 2
        for note in notes:
            if not args.site or any(d in note for d in domains):
                print(f"note: {note}")
    code = snippet_code()
    outcomes: dict[str, str] = {}
    for d in domains:
        auth = logins.get(d) or auth_for(d)
        if not auth:
            print(f"{d}: no login (not in the file and no {wp_name(d)} variable); skipped")
            outcomes[d] = "no login"
            continue
        try:
            s = session_for(auth)
            if args.with_code_snippets and not (args.inspect or args.dry_run) and not complete(ping(s, d)[1]):
                ensure_code_snippets(d, s)
            if args.isolate:
                outcomes[d] = isolate_helper(d, s, dt.date.today().isoformat())
                continue
            if args.reactivate:
                outcomes[d] = reactivate(d, s, [i.strip() for i in args.reactivate.split(",") if i.strip().isdigit()])
                continue
            today = dt.date.today().isoformat()
            outcomes[d] = (probe_site(d, s, record=True, day=today) if args.probe
                           else inspect_site(d, s, record=True, day=today) if args.inspect
                           else install_site(d, s, code, args.dry_run))
        except requests.RequestException as exc:
            print(f"{d}: stopped by a network error ({type(exc).__name__}); nothing more was sent")
            outcomes[d] = "failed"
    counts = {o: sum(1 for v in outcomes.values() if v == o) for o in dict.fromkeys(outcomes.values())}
    print("Done: " + ", ".join(f"{n} {o}" for o, n in counts.items()) if counts else "No WordPress sites selected.")
    return 0 if outcomes and all(o in DONE for o in outcomes.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
