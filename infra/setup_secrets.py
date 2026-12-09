"""Switch on everything the AEO engine can do, in one interactive pass.

For every repository secret the engine reads, this shows whether it is set, asks for the missing
ones (hidden input), checks each value against the real service before saving it, and saves it
with `gh secret set`. Values go straight from your keyboard to GitHub: they are never printed,
logged or written to disk. It then adds the Cloudflare bypass rule (infra/cloudflare_bypass.py)
and can start a full run on GitHub.

    .venv\\Scripts\\python.exe infra\\setup_secrets.py            # set what is missing
    .venv\\Scripts\\python.exe infra\\setup_secrets.py --check    # status only, asks nothing
    .venv\\Scripts\\python.exe infra\\setup_secrets.py --only OPENAI_API_KEY WP_AUTH_FRENCHYFAB_COM
    .venv\\Scripts\\python.exe infra\\setup_secrets.py --all      # re-enter secrets that are already set

    --search   only the Search Console, Bing and IndexNow keys
    --wordpress-file PATH   the WordPress logins for every site at once, from a table with Website,
               Username and Rest API (application password) columns. A wp-admin password column is never
               read; each login is checked against its site before it is saved.

When another portfolio repository's workflows read the Search Console or Bing key
(douphealth/amazon-optimization pulls the same data weekly), the setup offers to save it there too, so
one pass connects every engine. The Google key is read-only; the Bing key can also submit URLs for your
own verified sites. WordPress logins are never offered.

Press Enter at any prompt to skip that secret.
"""
from __future__ import annotations

import argparse
import getpass
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from aeo.config import load  # noqa: E402
from aeo.http import BROWSER  # noqa: E402

REPO = "douphealth/aeo-optimization"
SIBLINGS = ("douphealth/amazon-optimization", "douphealth/index-engine")
SEARCH = ("GSC_SERVICE_ACCOUNT_JSON", "BING_API_KEY")   # INDEXNOW_KEY is optional (--only): Bing URL Submission covers Bing
# keys a sibling engine reads for its own search-data pull; the Google key is read-only, the Bing key can also
# submit URLs for the owner's sites. WordPress logins and other write keys are never offered.
SHARED = {"GSC_SERVICE_ACCOUNT_JSON": "read-only Search Console and GA4 data",
          "BING_API_KEY": "Bing Webmaster data; the same key can submit URLs for your verified sites"}
Check = tuple[bool | None, str]  # (True ok / False wrong / None could not check, message)


@dataclass
class Secret:
    name: str
    group: str
    unlocks: str
    ask: Callable[[], dict[str, str] | None]   # returns {secret name: value}, or None to skip
    check: Callable[[dict[str, str]], Check]


# ---------------- prompts ----------------

def hidden(label: str) -> str:
    return getpass.getpass(f"  {label} (hidden, Enter to skip): ").strip()


def visible(label: str, default: str = "") -> str:
    shown = f" [{default}]" if default else ""
    return (input(f"  {label}{shown}: ").strip() or default)


def yes(label: str, default: bool) -> bool:
    ans = input(f"  {label} [{'Y/n' if default else 'y/N'}]: ").strip().lower()
    return default if not ans else ans.startswith("y")


def one(name: str, label: str) -> Callable[[], dict | None]:
    def ask():
        v = hidden(label)
        return {name: v} if v else None
    return ask


# ---------------- checks (each calls the real service with the value, read-only) ----------------

def _get(url: str, **kw) -> requests.Response | str:
    try:
        return requests.get(url, timeout=30, **kw)
    except requests.RequestException as exc:
        return type(exc).__name__


def _status(r, ok_msg: str) -> Check:
    if isinstance(r, str):
        return None, f"could not check ({r})"
    if r.status_code == 200:
        return True, ok_msg
    if r.status_code in (401, 403):
        return False, f"rejected ({r.status_code}): wrong or revoked key"
    return None, f"could not check (HTTP {r.status_code})"


def check_wp(domain: str) -> Callable[[dict], Check]:
    def check(vals: dict) -> Check:
        user, _, password = next(iter(vals.values())).partition(":")
        r = _get(f"https://{domain}/wp-json/wp/v2/users/me", params={"context": "edit"}, auth=(user, password),
                 headers={"User-Agent": BROWSER})
        if isinstance(r, str) or r.status_code != 200:
            return _status(r, "")
        me = r.json()
        caps, roles = me.get("capabilities") or {}, me.get("roles") or []
        if caps.get("edit_others_posts") or {"administrator", "editor"} & set(roles):
            return True, f"signed in as {me.get('name', user)} ({', '.join(roles) or 'editor'}): the fixer can edit posts"
        return False, f"signed in as {me.get('name', user)}, but this account cannot edit other authors' posts (needs Editor or Administrator)"
    return check


def check_openai(v: dict) -> Check:
    return _status(_get("https://api.openai.com/v1/models", headers={"Authorization": f"Bearer {v['OPENAI_API_KEY']}"}), "key works")


def check_anthropic(v: dict) -> Check:
    return _status(_get("https://api.anthropic.com/v1/models",
                        headers={"x-api-key": v["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"}), "key works")


def check_gemini(v: dict) -> Check:
    return _status(_get("https://generativelanguage.googleapis.com/v1beta/models",
                        headers={"x-goog-api-key": v["GEMINI_API_KEY"]}), "key works")


def check_perplexity(v: dict) -> Check:
    # No free read-only endpoint: a real call would cost money, so only the format is checked.
    return (True, "format looks right (not called: every Perplexity call is billed)") if v["PERPLEXITY_API_KEY"].startswith("pplx-") \
        else (False, "Perplexity keys start with pplx-")


def check_gsc(domains: list[str]) -> Callable[[dict], Check]:
    def check(v: dict) -> Check:
        info = json.loads(v["GSC_SERVICE_ACCOUNT_JSON"])
        try:
            from google.auth.transport.requests import AuthorizedSession
            from google.oauth2 import service_account
            creds = service_account.Credentials.from_service_account_info(info, scopes=["https://www.googleapis.com/auth/webmasters.readonly"])
            r = AuthorizedSession(creds).get("https://www.googleapis.com/webmasters/v3/sites", timeout=30)
        except Exception as exc:  # bad key material, network
            return False, f"Google refused the service account ({type(exc).__name__})"
        if r.status_code != 200:
            return _status(r, "")
        seen = {re.sub(r"^(sc-domain:|https?://)(www\.)?", "", s["siteUrl"]).rstrip("/") for s in r.json().get("siteEntry", [])}
        have = [d for d in domains if d.removeprefix("www.") in seen]
        miss = [d for d in domains if d not in have]
        msg = f"{info.get('client_email')} sees {len(have)} of {len(domains)} sites in Search Console"
        return True, msg + (f"; add it as a user on: {', '.join(miss)}" if miss else "")
    return check


REQUIRED = {"client_email", "private_key"}


def extract_service_account(text: str) -> tuple[dict | None, str]:
    """The service-account key in `text`, plus how it had to be read (never its values).

    Accepts the plain JSON file, and the same key with a label or other lines around it, a byte-order mark,
    doubled quotes ("" as spreadsheets and CSV exports write them) or backslash-escaped quotes (\" as in a
    quoted .env line)."""
    text = text.lstrip("\ufeff")
    variants = [("as is", text), ("doubled quotes undone", text.replace('""', '"')), ("escaped quotes undone", text.replace('\\"', '"'))]
    dec = json.JSONDecoder()
    for how, t in variants:
        start = t.find("{")
        while start != -1:
            try:
                obj, _ = dec.raw_decode(t, start)
            except ValueError:
                obj = None
            if isinstance(obj, dict) and REQUIRED <= set(obj) and "BEGIN PRIVATE KEY" in str(obj.get("private_key", "")):
                surrounded = t[:start].strip() or t[start:].strip()[-1:] != "}"
                return obj, how + (", text around it ignored" if surrounded else "")
            start = t.find("{", start + 1)
    return None, "no service-account key found (it needs client_email and a private_key)"


def ask_gsc() -> dict | None:
    p = visible("Path to the service-account key (.json, or a text file that contains it; Enter to skip)").strip('"').strip("'")
    if not p:
        return None
    try:
        raw = Path(p).expanduser().read_bytes()
    except OSError as exc:
        print(f"  cannot read it: {type(exc).__name__}")
        return None
    text = None
    for enc in ("utf-8-sig", "utf-16"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    info, how = extract_service_account(text or "")
    if info is None:
        print(f"  {how}")
        return None
    if how != "as is":
        print(f"  read the key ({how})")
    return {"GSC_SERVICE_ACCOUNT_JSON": json.dumps(info, separators=(",", ":"))}


def check_bing(domains: list[str]) -> Callable[[dict], Check]:
    def check(v: dict) -> Check:
        r = _get("https://ssl.bing.com/webmaster/api.svc/json/GetUserSites", params={"apikey": v["BING_API_KEY"]})
        if isinstance(r, str) or r.status_code != 200:
            return _status(r, "")
        urls = {re.sub(r"^https?://(www\.)?", "", (s.get("Url") or "")).rstrip("/") for s in (r.json().get("d") or [])}
        have = [d for d in domains if d.removeprefix("www.") in urls]
        return True, f"key works; {len(have)} of {len(domains)} sites verified in Bing Webmaster Tools"
    return check


def check_indexnow(domains: list[str]) -> Callable[[dict], Check]:
    def check(v: dict) -> Check:
        key = v["INDEXNOW_KEY"]
        if not re.fullmatch(r"[A-Za-z0-9-]{8,128}", key):
            return False, "IndexNow keys are 8-128 letters, digits or dashes"
        hosted = []
        for d in domains:
            r = _get(f"https://{d}/{key}.txt", headers={"User-Agent": BROWSER})
            if not isinstance(r, str) and r.status_code == 200 and key in r.text[:500]:
                hosted.append(d)
        missing = [d for d in domains if d not in hosted]
        return True, f"key file found on {len(hosted)} of {len(domains)} sites" + (f"; upload {key[:4]}....txt to: {', '.join(missing)}" if missing else "")
    return check


def check_url(pattern: str, what: str) -> Callable[[dict], Check]:
    return lambda v: (True, "format looks right (no test message sent)") if re.match(pattern, next(iter(v.values()))) \
        else (False, f"not a {what} URL")


def check_telegram(v: dict) -> Check:
    tok = v["TELEGRAM_BOT_TOKEN"]
    r = _get(f"https://api.telegram.org/bot{tok}/getMe")
    if isinstance(r, str) or r.status_code != 200:
        return _status(r, "")
    return True, f"bot @{r.json().get('result', {}).get('username', '?')} works"


def check_chat(v: dict) -> Check:
    return (True, "format looks right") if re.fullmatch(r"-?\d{3,20}|@\w{4,}", next(iter(v.values()))) else (False, "a chat id is a number (or @channel)")


def ask_reddit() -> dict | None:
    cid = visible("Reddit app client id (Enter to skip)")
    if not cid:
        return None
    sec = hidden("Reddit app secret")
    if not sec:
        return None
    ua = visible("User-Agent", "python:aeo-engine:v1.0 (read-only research)")
    return {"REDDIT_CLIENT_ID": cid, "REDDIT_CLIENT_SECRET": sec, "REDDIT_USER_AGENT": ua}


def check_reddit(v: dict) -> Check:
    try:
        r = requests.post("https://www.reddit.com/api/v1/access_token", data={"grant_type": "client_credentials"},
                          auth=(v["REDDIT_CLIENT_ID"], v["REDDIT_CLIENT_SECRET"]), headers={"User-Agent": v["REDDIT_USER_AGENT"]}, timeout=30)
    except requests.RequestException as exc:
        return None, f"could not check ({type(exc).__name__})"
    if r.status_code == 200 and "access_token" in r.text:
        return True, "app credentials work (read-only token issued)"
    return _status(r, "")


def ask_wp(domain: str) -> Callable[[], dict | None]:
    def ask():
        user = visible(f"WordPress user name for {domain} (Enter to skip)")
        if not user:
            return None
        pw = hidden("Application password (WP admin > Users > Profile > Application Passwords)")
        return {wp_name(domain): f"{user}:{pw}"} if pw else None
    return ask


def wp_name(domain: str) -> str:
    return "WP_AUTH_" + re.sub(r"[^A-Za-z0-9]", "_", domain).upper()


# Column headers the WordPress credentials file may use. Only the application-password column is read: a
# column that holds the wp-admin login password (or is just called "password") is never touched.
SITE_COLS = ("website", "site", "url", "domain")
USER_COLS = ("username", "user name", "user", "login")
APP_COLS = ("rest api", "application password", "app password", "rest", "api")
APP_PASSWORD = re.compile(r"[A-Za-z0-9]{4}( ?[A-Za-z0-9]{4}){5}")  # WordPress: 24 characters, groups of 4


def _host(value: str) -> str:
    from urllib.parse import urlparse
    v = value.strip()
    host = (urlparse(v if "://" in v else "https://" + v).hostname or "").lower()
    return host[4:] if host.startswith("www.") else host


def _column(header: list[str], names: tuple[str, ...]) -> int | None:
    norm = [re.sub(r"[^a-z ]", " ", h.lower()).strip() for h in header]
    for name in names:                       # most specific name first
        for i, h in enumerate(norm):
            if h == name or (len(name) > 4 and name in h and "admin" not in h):
                return i
    return None


def read_wp_file(path: str | Path, domains: list[str]) -> tuple[dict[str, str], list[str]]:
    """{WP_AUTH_<DOMAIN>: "user:application password"} for each configured site in a credentials table,
    plus notes about rows that were not used. Tab- or comma-separated, with a header row naming the site,
    user name and application-password ("Rest API") columns. No value is ever put in a note."""
    import csv
    text = Path(str(path).strip().strip('"')).read_text(encoding="utf-8-sig", errors="replace")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return {}, ["the file is empty"]
    delim = "\t" if "\t" in lines[0] else ","
    rows = list(csv.reader(lines, delimiter=delim))
    header = rows[0]
    site_i, user_i, app_i = _column(header, SITE_COLS), _column(header, USER_COLS), _column(header, APP_COLS)
    if None in (site_i, user_i, app_i):
        return {}, ["the header row needs a site column, a user name column and an application-password "
                    "column (named e.g. Website, Username, Rest API)"]
    wanted = {_host(d): d for d in domains}
    out: dict[str, str] = {}
    notes: list[str] = []
    for n, row in enumerate(rows[1:], start=2):
        if len(row) <= max(site_i, user_i, app_i):
            notes.append(f"row {n}: too few columns")
            continue
        host, user, app = _host(row[site_i]), row[user_i].strip(), row[app_i].strip()
        domain = wanted.get(host)
        if not domain:
            notes.append(f"row {n}: {host or 'no site'} is not in sites.yaml")
        elif not user or not app:
            notes.append(f"{domain}: user name or application password is empty")
        elif not APP_PASSWORD.fullmatch(app):
            notes.append(f"{domain}: the application-password value is not in WordPress's format "
                         "(24 letters and digits, in groups of 4); not used")
        else:
            out[wp_name(domain)] = f"{user}:{app}"
    missing = [d for d in domains if wp_name(d) not in out and not any(d in note for note in notes)]
    notes += [f"{d}: not in the file" for d in missing]
    return out, notes


# ---------------- catalogue ----------------

def catalogue(cfg) -> list[Secret]:
    domains = [s.domain for s in cfg.sites]
    out = [Secret(wp_name(s.domain), "WordPress fixer", f"automatic fixes on {s.domain} ({', '.join(cfg.fixes_for(s)) or 'none configured'}) and approved content refreshes, with backups",
                  ask_wp(s.domain), check_wp(s.domain)) for s in cfg.sites if s.wordpress]
    out += [
        Secret("OPENAI_API_KEY", "AI answer engines", "ChatGPT answers in the AI-answer tracker", one("OPENAI_API_KEY", "OpenAI API key"), check_openai),
        Secret("PERPLEXITY_API_KEY", "AI answer engines", "Perplexity answers", one("PERPLEXITY_API_KEY", "Perplexity API key"), check_perplexity),
        Secret("GEMINI_API_KEY", "AI answer engines", "Gemini answers (Google AI Overviews proxy)", one("GEMINI_API_KEY", "Gemini API key"), check_gemini),
        Secret("ANTHROPIC_API_KEY", "AI answer engines", "Claude answers, plus drafting (intros, FAQs, titles, replies)", one("ANTHROPIC_API_KEY", "Anthropic API key"), check_anthropic),
        Secret("GSC_SERVICE_ACCOUNT_JSON", "Search data", "live Search Console + GA4 data (else read from amazon-optimization)", ask_gsc, check_gsc(domains)),
        Secret("BING_API_KEY", "Search data", "live Bing Webmaster data", one("BING_API_KEY", "Bing Webmaster API key"), check_bing(domains)),
        Secret("INDEXNOW_KEY", "Search data", "optional: IndexNow for new and fixed pages (Bing is already covered by Bing URL Submission)", one("INDEXNOW_KEY", "IndexNow key"), check_indexnow(domains)),
        Secret("SLACK_WEBHOOK_URL", "Delivery", "reports to a Slack channel", one("SLACK_WEBHOOK_URL", "Slack webhook URL (channel)"),
               check_url(r"https://hooks\.slack\.com/services/", "Slack webhook")),
        Secret("SLACK_OWNER_WEBHOOK_URL", "Delivery", "owner DMs in Slack", one("SLACK_OWNER_WEBHOOK_URL", "Slack webhook URL (your DM)"),
               check_url(r"https://hooks\.slack\.com/services/", "Slack webhook")),
        Secret("DISCORD_WEBHOOK_URL", "Delivery", "reports to a Discord channel", one("DISCORD_WEBHOOK_URL", "Discord webhook URL (channel)"),
               check_url(r"https://(discord|discordapp)\.com/api/webhooks/", "Discord webhook")),
        Secret("DISCORD_OWNER_WEBHOOK_URL", "Delivery", "owner DMs in Discord", one("DISCORD_OWNER_WEBHOOK_URL", "Discord webhook URL (your DM)"),
               check_url(r"https://(discord|discordapp)\.com/api/webhooks/", "Discord webhook")),
        Secret("TELEGRAM_BOT_TOKEN", "Delivery", "Telegram delivery (with a chat id below)", one("TELEGRAM_BOT_TOKEN", "Telegram bot token"), check_telegram),
        Secret("TELEGRAM_CHAT_ID", "Delivery", "reports to a Telegram chat", lambda: ({"TELEGRAM_CHAT_ID": v} if (v := visible("Telegram chat id (Enter to skip)")) else None), check_chat),
        Secret("TELEGRAM_OWNER_CHAT_ID", "Delivery", "owner DMs in Telegram", lambda: ({"TELEGRAM_OWNER_CHAT_ID": v} if (v := visible("Your Telegram chat id (Enter to skip)")) else None), check_chat),
        Secret("REDDIT_CLIENT_ID", "Reddit research", "fresh Reddit threads (read-only, approved API access)", ask_reddit, check_reddit),
    ]
    return out


# ---------------- GitHub ----------------

def gh(*args: str, value: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["gh", *args], input=value, text=True, capture_output=True)


def existing(repo: str) -> set[str]:
    r = gh("secret", "list", "--repo", repo)
    if r.returncode != 0:
        raise SystemExit(f"gh cannot list the repository's secrets: {r.stderr.strip()[:200]}. Run `gh auth login` first.")
    return {line.split("\t", 1)[0] for line in r.stdout.splitlines() if line.strip()}


def readers(repo: str) -> set[str]:
    """Secret names a repository's workflow files reference (empty when gh cannot read them)."""
    r = gh("api", f"repos/{repo}/contents/.github/workflows", "--jq", ".[].path")
    names: set[str] = set()
    if r.returncode != 0:
        return names
    for path in r.stdout.split():
        f = gh("api", f"repos/{repo}/contents/{path}", "-H", "Accept: application/vnd.github.raw")
        if f.returncode == 0:
            names |= set(re.findall(r"secrets\.([A-Z0-9_]+)", f.stdout))
    return names


def sibling_targets(name: str, siblings: tuple[str, ...], cache: dict[str, set[str]]) -> list[str]:
    """Sibling repositories whose workflows read this shared data key."""
    if name not in SHARED:
        return []
    for repo in siblings:
        if repo not in cache:
            cache[repo] = readers(repo)
    return [repo for repo in siblings if name in cache[repo]]


def save(repo: str, vals: dict[str, str]) -> bool:
    ok = True
    for name, value in vals.items():
        r = gh("secret", "set", name, "--repo", repo, value=value)
        print(f"  {'saved' if r.returncode == 0 else 'NOT saved: ' + r.stderr.strip()[:160]} -> {name}")
        ok &= r.returncode == 0
    return ok


# ---------------- main ----------------

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="show what is set; ask nothing")
    ap.add_argument("--all", action="store_true", help="also re-enter secrets that are already set")
    ap.add_argument("--only", nargs="*", help="only these secret names")
    ap.add_argument("--repo", default=REPO)
    ap.add_argument("--search", action="store_true", help="only the Search Console, Bing and IndexNow keys")
    ap.add_argument("--wordpress", action="store_true", help="only the WordPress application passwords (fixes and content refreshes)")
    ap.add_argument("--wordpress-file", metavar="PATH",
                    help="read the WordPress user names and application passwords from a table (columns e.g. "
                         "Website, Username, Rest API); any login-password column is never read")
    ap.add_argument("--siblings", nargs="*", default=list(SIBLINGS), help="other portfolio repositories to offer shared data keys to")
    ap.add_argument("--no-cloudflare", action="store_true", help="skip the Cloudflare bypass rule step")
    args = ap.parse_args(argv)

    cfg = load(ROOT / "sites.yaml")
    have = existing(args.repo)
    only = list(args.only or []) + (list(SEARCH) if args.search else [])
    if args.wordpress or args.wordpress_file:
        only += [wp_name(s.domain) for s in cfg.sites if s.wordpress]
    items = [s for s in catalogue(cfg) if not only or s.name in only]
    # the owner decided not to use any AI provider (sites.yaml ai.provider none): the AI keys are never asked for,
    # unless named with --only; --check shows them as not used
    ai_keys = {"OPENAI_API_KEY", "PERPLEXITY_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY"}
    not_used = [s for s in items if getattr(cfg, "ai_off", False) and s.name in ai_keys and not (args.only and s.name in args.only)]
    items = [s for s in items if s not in not_used]
    if args.wordpress_file:
        try:
            from_file, notes = read_wp_file(args.wordpress_file, [s.domain for s in cfg.sites if s.wordpress])
        except OSError as exc:
            print(f"cannot read {args.wordpress_file}: {type(exc).__name__}")
            return 2
        print(f"Read {len(from_file)} WordPress login(s) from the file (user name + application password only).")
        for note in notes:
            print(f"  note: {note}")
        for s in items:
            if s.name.startswith("WP_AUTH_"):
                s.ask = (lambda name: lambda: ({name: from_file[name]} if name in from_file else None))(s.name)
    args.only = only or None
    print(f"AEO engine secrets for {args.repo}: {sum(s.name in have for s in items)} of {len(items)} set\n")
    if args.check:
        group = ""
        for s in items:
            if s.group != group:
                group = s.group
                print(group)
            print(f"  {'set    ' if s.name in have else 'missing'}  {s.name:42} {s.unlocks}")
        for s in not_used:
            print(f"  not used  {s.name:40} AI provider: not used (owner decision, sites.yaml ai.provider none)")
        print(f"\n  {'set    ' if 'AEO_BYPASS_TOKEN' in have else 'missing'}  {'AEO_BYPASS_TOKEN':42} crawler check past Cloudflare bot challenges")
        cache: dict[str, set[str]] = {}
        for name in sorted(SHARED):
            for repo in sibling_targets(name, tuple(args.siblings), cache):
                r = gh("secret", "list", "--repo", repo)
                there = {line.split("\t", 1)[0] for line in r.stdout.splitlines()} if r.returncode == 0 else set()
                print(f"  {'set    ' if name in there else 'missing'}  {name:42} also read by {repo}")
        return 0
    if not sys.stdin.isatty():
        print("This setup asks for secrets: run it in a terminal (or use --check).")
        return 2
    try:
        return interactive(args, items, have, tuple(args.siblings))
    except (EOFError, KeyboardInterrupt):
        print("\nStopped. Secrets saved before this point are kept; nothing else was changed.")
        return 1


def interactive(args, items: list[Secret], have: set[str], siblings: tuple[str, ...] = ()) -> int:
    saved, group, cf_done = [], "", False
    cache: dict[str, set[str]] = {}
    for s in items:
        if s.name in have and not args.all:
            continue
        if s.group != group:
            group = s.group
            print(f"\n== {group} ==")
        print(f"\n{s.name} - {s.unlocks}")
        vals = s.ask()
        if not vals:
            print("  skipped")
            continue
        ok, msg = s.check(vals)
        print(f"  {'OK' if ok else 'PROBLEM' if ok is False else 'UNCHECKED'}: {msg}")
        if ok is False and not yes("Save it anyway?", False):
            print("  not saved")
            continue
        if save(args.repo, vals):
            saved.append(s.name)
            for name, value in vals.items():
                for repo in sibling_targets(name, siblings, cache):
                    if yes(f"{repo} reads {name} too ({SHARED[name]}). Save it there as well?", True):
                        save(repo, {name: value})

    if not args.no_cloudflare and not args.only:
        print("\n== Cloudflare bypass rule ==\nLets the GitHub runner's crawler check past bot challenges on your zones.")
        print("Needs a Cloudflare API token with Zone > Zone > Read and Zone > WAF > Edit (used once, never saved).")
        cf = hidden("Cloudflare API token")
        if cf:
            import os
            import importlib.util
            spec = importlib.util.spec_from_file_location("cloudflare_bypass", ROOT / "infra" / "cloudflare_bypass.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            os.environ["CLOUDFLARE_API_TOKEN"] = cf
            try:
                cf_done = mod.main(["--apply"]) == 0
            finally:
                os.environ.pop("CLOUDFLARE_API_TOKEN", None)
        else:
            print("  skipped")

    print(f"\nSaved {len(saved)} secret(s): {', '.join(saved) or 'none'}")
    if (saved or cf_done) and yes("Start a full autopilot run on GitHub now?", True):
        r = gh("workflow", "run", "aeo-autopilot.yml", "--repo", args.repo, "-f", "command=autopilot")
        print("  started: https://github.com/" + args.repo + "/actions" if r.returncode == 0 else "  could not start: " + r.stderr.strip()[:200])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
