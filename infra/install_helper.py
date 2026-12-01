"""Install the AEO engine helper on the portfolio's WordPress sites (run by the owner).

The helper (infra/wordpress/aeo-engine-helper.php) lets the engine save markup and link fixes without moving a
post's modified date, and write the Yoast or Rank Math SEO title and description over REST. Its header says
exactly what it does; it adds nothing else.

    .venv\\Scripts\\python.exe infra\\install_helper.py --wordpress-file logins.tsv              # every WordPress site
    .venv\\Scripts\\python.exe infra\\install_helper.py --wordpress-file logins.tsv --site frenchyfab.com
    .venv\\Scripts\\python.exe infra\\install_helper.py --wordpress-file logins.tsv --dry-run    # look, change nothing

Logins: the same table infra/setup_secrets.py --wordpress-file reads (Website, Username and Rest API columns; a
wp-admin password column is never read). A site missing from the file uses its WP_AUTH_<DOMAIN> environment
variable when that is set. No login value is ever printed.

Per site:
1. GET /wp-json/aeo/v1/ping. When the helper already answers with every feature, nothing is done.
2. When the Code Snippets plugin's REST API (/wp-json/code-snippets/v1/snippets) answers this login (Code Snippets
   lets Administrators only), the helper is saved as a snippet named "AEO engine helper" that runs everywhere,
   activated (Code Snippets checks the code before it switches it on), and checked through the ping. If the ping
   then fails with a server error or no answer, the snippet is switched off again at once.
3. Otherwise it prints the manual steps: copy the file into wp-content/mu-plugins/.
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "infra"))
from aeo.config import load  # noqa: E402
from aeo.http import BROWSER  # noqa: E402
from aeo.wp import HELPER_FEATURES, auth_for  # noqa: E402
from setup_secrets import read_wp_file, wp_name  # noqa: E402

HELPER_FILE = ROOT / "infra" / "wordpress" / "aeo-engine-helper.php"
SNIPPET_NAME = "AEO engine helper"
SNIPPET_DESC = ("Lets the AEO engine save markup and link fixes without moving modified dates, and write SEO titles "
                "and descriptions over REST. Source: infra/wordpress/aeo-engine-helper.php in douphealth/aeo-optimization.")
DONE = ("present", "installed", "would install")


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
        r = s.get(f"https://{domain}/wp-json/aeo/v1/ping", timeout=30)
    except requests.RequestException:
        return 0, {}
    data = _json(r) if r.status_code == 200 else None
    return r.status_code, data if isinstance(data, dict) else {}


def complete(data: dict) -> bool:
    return isinstance(data.get("version"), int) and HELPER_FEATURES <= set(data.get("features") or [])


def manual(domain: str, say=print) -> None:
    say(f"  Manual install for {domain}:\n"
        f"    1. Copy {HELPER_FILE.relative_to(ROOT).as_posix()} into wp-content/mu-plugins/ on the server (SFTP or the host's\n"
        f"       file manager; create the mu-plugins folder if it is missing; the file goes directly in it, not in a subfolder).\n"
        f"    2. Must-use plugins load by themselves: there is nothing to activate.\n"
        f"    3. Check: python infra/install_helper.py --site {domain} --dry-run reports that the helper answers.")


def install_site(domain: str, s: requests.Session, code: str, dry_run: bool = False, say=print) -> str:
    """One site: "present", "installed", "would install", "manual" (printed the manual steps) or "failed"."""
    status, data = ping(s, domain)
    if complete(data):
        say(f"{domain}: the helper answers (version {data['version']}, SEO plugin {data.get('seo_plugin', 'none')}); nothing to do")
        return "present"
    api = f"https://{domain}/wp-json/code-snippets/v1/snippets"
    try:
        r = s.get(api, timeout=30)
    except requests.RequestException as exc:
        say(f"{domain}: helper not answering (ping HTTP {status}); Code Snippets not reachable ({type(exc).__name__})")
        manual(domain, say)
        return "manual"
    snippets = _json(r) if r.status_code == 200 else None
    if not isinstance(snippets, list):
        why = {401: "this login was rejected", 403: "this login may not manage snippets (Code Snippets lets Administrators only)",
               404: "the Code Snippets plugin (or its REST API) is not installed"}.get(r.status_code, _why(r))
        say(f"{domain}: helper not answering (ping HTTP {status}); Code Snippets: {why}")
        manual(domain, say)
        return "manual"
    mine = next((x for x in snippets if isinstance(x, dict) and x.get("name") == SNIPPET_NAME), None)
    same = bool(mine) and (mine.get("code") or "").strip() == code.strip()
    if mine and same and mine.get("active"):
        say(f"{domain}: snippet {mine.get('id')} is active with this code, but the ping answers HTTP {status}: open "
            "Snippets in wp-admin for an error, clear any page cache for /wp-json/, or use the manual steps")
        manual(domain, say)
        return "failed"
    if dry_run:
        say(f"{domain}: helper not answering (ping HTTP {status}); would {'update and activate' if mine else 'create and activate'} "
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
    r = s.post(f"{api}/{sid}/activate", timeout=60)
    act = _json(r)
    if r.status_code != 200 or not (isinstance(act, dict) and act.get("active")):
        say(f"{domain}: Code Snippets did not activate snippet {sid} ({_why(r)}); it stays off")
        manual(domain, say)
        return "failed"
    status, data = ping(s, domain)
    if complete(data):
        say(f"{domain}: installed as Code Snippets snippet {sid}; the helper answers (features {', '.join(sorted(data['features']))}, "
            f"SEO plugin {data.get('seo_plugin', 'none')})")
        return "installed"
    if status == 0 or status >= 500:
        s.post(f"{api}/{sid}/deactivate", timeout=60)
        say(f"{domain}: after activation the ping answered {f'HTTP {status}' if status else 'nothing'}; snippet {sid} was switched off again")
        manual(domain, say)
        return "failed"
    say(f"{domain}: snippet {sid} is active but the ping answers HTTP {status}: clear any page cache for /wp-json/ and run "
        "this again, or use the manual steps")
    manual(domain, say)
    return "failed"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--wordpress-file", metavar="PATH",
                    help="the WordPress logins table (columns e.g. Website, Username, Rest API); any login-password column is never read")
    ap.add_argument("--site", action="append", metavar="DOMAIN", help="only this site (repeat for more)")
    ap.add_argument("--dry-run", action="store_true", help="look only: ask the helper and Code Snippets, change nothing")
    args = ap.parse_args(argv)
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
            outcomes[d] = install_site(d, session_for(auth), code, args.dry_run)
        except requests.RequestException as exc:
            print(f"{d}: stopped by a network error ({type(exc).__name__}); nothing more was sent")
            outcomes[d] = "failed"
    counts = {o: sum(1 for v in outcomes.values() if v == o) for o in dict.fromkeys(outcomes.values())}
    print("Done: " + ", ".join(f"{n} {o}" for o, n in counts.items()) if counts else "No WordPress sites selected.")
    return 0 if outcomes and all(o in DONE for o in outcomes.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
