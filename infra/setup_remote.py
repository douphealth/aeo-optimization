"""Turn on the dashboard's remote control (approve refreshes, close actions, pause sites, start runs).

What it does, on your Cloudflare account and nothing else:
  1. puts a Cloudflare Access login in front of the dashboard (<project>.pages.dev and every preview address
     *.<project>.pages.dev): only the emails you name can open it; they sign in with a one-time code
  2. stores on the Pages project: GITHUB_TOKEN (encrypted), GITHUB_REPO, CF_ACCESS_TEAM_DOMAIN,
     CF_ACCESS_AUD, ALLOWED_EMAILS and DASHBOARD_HOST, which the control API (functions/api/) needs to write
  3. deploys the Worker infra/wake-worker.js with an hourly cron that starts the autopilot (GitHub's own schedule
     fires about once a day); it keeps the same GitHub token as an encrypted secret and has no public address
  4. redeploys the dashboard so the settings take effect, then checks the login is enforced

You need:
  - a Cloudflare API token with Account > Cloudflare Pages > Edit, Account > Workers Scripts > Edit,
    Account > Access: Apps and Policies > Edit
    and Account > Access: Organizations, Identity Providers, and Groups > Read (Zero Trust must be on:
    one.dash.cloudflare.com, the free plan is enough)
  - a GitHub fine-grained token for this repository only, with Actions: Read and write and
    Contents: Read and write (https://github.com/settings/personal-access-tokens/new)

    .venv\\Scripts\\python.exe infra\\setup_remote.py --emails you@example.com
    .venv\\Scripts\\python.exe infra\\setup_remote.py --check          # show the current state, change nothing

Tokens are read with hidden input (or $env:CLOUDFLARE_API_TOKEN / $env:GITHUB_DASHBOARD_TOKEN) and never printed.
"""
from __future__ import annotations

import argparse
import getpass
import os
import re
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "infra"))
from cloudflare_bypass import API, CF, errors  # noqa: E402

REPO = "douphealth/aeo-optimization"
APP_NAME = "AEO dashboard"


def hidden(label: str) -> str:
    return getpass.getpass(f"  {label}: ").strip()


def first(data: dict) -> list[dict]:
    r = data.get("result")
    return r if isinstance(r, list) else ([r] if isinstance(r, dict) else [])


def account(cf: CF, wanted: str = "") -> dict | None:
    code, data = cf.call("GET", "/accounts?per_page=50")
    accts = first(data) if code == 200 else []
    if wanted:
        accts = [a for a in accts if wanted in (a.get("id"), a.get("name"))]
    if len(accts) == 1:
        return accts[0]
    if not accts:
        print(f"  no Cloudflare account visible to this token ({errors(data)})")
        return None
    for i, a in enumerate(accts, 1):
        print(f"  {i}. {a.get('name')}")
    pick = input("  Which account? ").strip()
    return accts[int(pick) - 1] if pick.isdigit() and 0 < int(pick) <= len(accts) else None


def app_domains(app: dict) -> set[str]:
    doms = [app.get("domain", "")] + [d.get("uri", "") if isinstance(d, dict) else d for d in app.get("destinations") or []] \
        + list(app.get("self_hosted_domains") or [])
    return {str(d).rstrip("/").lower() for d in doms if d}


def access_app(cf: CF, acct: str, domain: str) -> dict | None:
    code, data = cf.call("GET", f"/accounts/{acct}/access/apps?per_page=100")
    for app in first(data) if code == 200 else []:
        if domain in app_domains(app):
            return app
    return None


def ensure_policy(cf: CF, acct: str, app: dict, emails: list[str], apply: bool) -> str:
    code, data = cf.call("GET", f"/accounts/{acct}/access/apps/{app['id']}/policies")
    for p in first(data) if code == 200 else []:
        have = {(i.get("email") or {}).get("email", "").lower() for i in p.get("include") or [] if isinstance(i, dict)}
        if p.get("decision") == "allow" and set(emails) <= have:
            return f"login policy allows {', '.join(sorted(have))}"
    if not apply:
        return f"would add a login policy for {', '.join(emails)}"
    body = {"name": "Owner", "decision": "allow", "precedence": 1, "include": [{"email": {"email": e}} for e in emails]}
    code, data = cf.call("POST", f"/accounts/{acct}/access/apps/{app['id']}/policies", body)
    if code not in (200, 201):
        raise SystemExit(f"  could not add the login policy: {errors(data)}")
    return f"login policy added for {', '.join(emails)}"


def policy_emails(cf: CF, acct: str, app: dict) -> list[str]:
    """The emails the Access app's allow policies name (v22 review, C32.A): the control API's ALLOWED_EMAILS when the
    owner gave no --emails. Empty when none can be read: then nothing is saved (the API would refuse every write)."""
    code, data = cf.call("GET", f"/accounts/{acct}/access/apps/{app['id']}/policies")
    out = set()
    for p in first(data) if code == 200 else []:
        if p.get("decision") != "allow":
            continue
        for i in p.get("include") or []:
            e = ((i.get("email") or {}).get("email", "") if isinstance(i, dict) else "").strip().lower()
            if re.match(r"[^@\s]+@[^@\s]+\.[a-z]{2,}$", e, re.I):
                out.add(e)
    return sorted(out)


def record_setup(host: str, names: list[str], allowed: int) -> None:
    """control/remote-setup.json: what this setup saved on the Pages project (variable names and the allow list's
    size, never a value or an email), so doctor can tell a missing allow list (v22 review, C32.A). Commit it."""
    import json
    from datetime import datetime, timezone
    path = ROOT / "control" / "remote-setup.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"saved": datetime.now(timezone.utc).isoformat(timespec="seconds"), "host": host,
                                "env": names, "allowed_emails": allowed}, indent=2) + "\n", encoding="utf-8")


def check_github(token: str, repo: str) -> str | None:
    h = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    try:
        r = requests.get(f"https://api.github.com/repos/{repo}", headers=h, timeout=20)
        w = requests.get(f"https://api.github.com/repos/{repo}/actions/workflows", headers=h, timeout=20)
    except requests.RequestException as exc:
        return f"GitHub did not answer: {type(exc).__name__}"
    if r.status_code != 200:
        return f"the token cannot read {repo} (HTTP {r.status_code})"
    if not (r.json().get("permissions") or {}).get("push"):
        return f"the token cannot write to {repo}: give it Contents: Read and write"
    if w.status_code != 200:
        return f"the token cannot see {repo}'s workflows: give it Actions: Read and write"
    return None


WAKE_SCRIPT = "aeo-autopilot-wake"
WAKE_CRON = "47 * * * *"        # half an hour off GitHub's own "17 * * * *", so the two seldom meet


def deploy_wake(cf: CF, acct: str, gh_token: str, repo: str) -> str:
    """Upload infra/wake-worker.js as a Worker with an hourly cron that dispatches the autopilot (wake=true). Needs
    Account > Workers Scripts > Edit on the Cloudflare token. Returns one line for the owner; never raises."""
    import json
    metadata = {"main_module": "worker.js", "compatibility_date": "2026-11-01",
                "bindings": [{"type": "secret_text", "name": "GITHUB_TOKEN", "text": gh_token},
                             {"type": "plain_text", "name": "GITHUB_REPO", "text": repo}]}
    script = (ROOT / "infra" / "wake-worker.js").read_bytes()
    try:
        r = cf.s.request("PUT", f"{API}/accounts/{acct}/workers/scripts/{WAKE_SCRIPT}", timeout=60,
                         headers={"Content-Type": None},     # requests sets the multipart boundary itself
                         files={"metadata": (None, json.dumps(metadata), "application/json"),
                                "worker.js": ("worker.js", script, "application/javascript+module")})
        data = r.json() if r.content else {}
    except (requests.RequestException, ValueError) as e:
        return f"hourly wake-up not set up ({type(e).__name__}); GitHub's own schedule still runs"
    if r.status_code != 200:
        hint = " (give the Cloudflare token Account > Workers Scripts > Edit)" if r.status_code in (401, 403) else ""
        return f"hourly wake-up not set up: {errors(data)}{hint}; GitHub's own schedule still runs"
    try:
        code, data = cf.call("PUT", f"/accounts/{acct}/workers/scripts/{WAKE_SCRIPT}/schedules", [{"cron": WAKE_CRON}])
    except requests.RequestException as e:
        return f"wake-up Worker uploaded but its cron was not set ({type(e).__name__}); run this again"
    if code != 200:
        return f"wake-up Worker uploaded but its cron was refused: {errors(data)}"
    return f"hourly wake-up on: Worker {WAKE_SCRIPT} starts the autopilot at :47 every hour (the gate skips it when a run is busy)"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--project", default="aeo-optimization", help="Cloudflare Pages project name")
    ap.add_argument("--emails", default="", help="comma-separated emails allowed to sign in and make changes")
    ap.add_argument("--account", default="", help="Cloudflare account id or name (when the token sees several)")
    ap.add_argument("--repo", default=REPO)
    ap.add_argument("--check", action="store_true", help="show the current state; change nothing")
    args = ap.parse_args(argv)
    apply = not args.check

    token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip() or hidden("Cloudflare API token")
    if not token:
        return 1
    cf = CF(token)
    acct = account(cf, args.account)
    if not acct:
        return 1
    a = acct["id"]
    code, data = cf.call("GET", f"/accounts/{a}/pages/projects/{args.project}")
    if code != 200:
        print(f"  Pages project {args.project!r} not found ({errors(data)})")
        return 1
    project = data["result"]
    domain = project.get("subdomain") or f"{args.project}.pages.dev"
    env_names = sorted(((project.get("deployment_configs") or {}).get("production") or {}).get("env_vars") or {})
    print(f"Dashboard: https://{domain}  (Pages settings set: {', '.join(env_names) or 'none'})")

    code, data = cf.call("GET", f"/accounts/{a}/access/organizations")
    team = (data.get("result") or {}).get("auth_domain") if code == 200 else None
    if not team:
        print("  Zero Trust is not set up on this account (or the token lacks Access: Organizations read).\n"
              "  Open https://one.dash.cloudflare.com, pick a team name (the free plan is enough), then run this again.")
        return 1
    print(f"Access team: {team}")

    emails = [e.strip().lower() for e in (args.emails or "").split(",") if re.match(r"[^@\s]+@[^@\s]+\.[a-z]{2,}$", e.strip(), re.I)]
    app = access_app(cf, a, domain)
    if app is None:
        if not apply:
            print(f"  no Access login on {domain} yet: the dashboard is public and remote control is off")
            return 0
        if not emails:
            raw = input("  Emails allowed to sign in (comma-separated): ")
            emails = [e.strip().lower() for e in raw.split(",") if "@" in e]
        if not emails:
            print("  at least one email is needed")
            return 1
        code, data = cf.call("POST", f"/accounts/{a}/access/apps", {
            "name": APP_NAME, "domain": domain, "self_hosted_domains": [domain, f"*.{domain}"], "type": "self_hosted",
            "session_duration": "720h", "app_launcher_visible": True, "auto_redirect_to_identity": False})
        if code not in (200, 201):
            print(f"  could not create the Access login: {errors(data)}")
            return 1
        app = data["result"]
        print(f"  Access login created for {domain}")
    else:
        print(f"  Access login already protects {domain}")
        if f"*.{domain}" not in app_domains(app):
            if apply:
                body = {k: app[k] for k in ("name", "type", "session_duration", "app_launcher_visible") if k in app}
                body.update(domain=domain, self_hosted_domains=sorted(app_domains(app) | {domain, f"*.{domain}"}))
                code, data = cf.call("PUT", f"/accounts/{a}/access/apps/{app['id']}", body)
                print(f"  preview addresses *.{domain} {'now need the login too' if code == 200 else 'could not be added: ' + errors(data)}")
            else:
                print(f"  preview addresses *.{domain} are not behind the login yet")
    if emails:
        print("  " + ensure_policy(cf, a, app, emails, apply))
    if not apply:
        return 0
    if not emails:
        emails = policy_emails(cf, a, app)
        if emails:
            print(f"  allow list taken from the login policy: {', '.join(emails)}")
    if not emails:
        # v22 review (C32.A): the control API refuses every write, the pause included, without ALLOWED_EMAILS
        print("  no allowed emails: pass --emails owner@example.com (the login policy names none); nothing saved")
        return 1

    gh_token = os.environ.get("GITHUB_DASHBOARD_TOKEN", "").strip() or hidden(f"GitHub fine-grained token for {args.repo}")
    problem = check_github(gh_token, args.repo) if gh_token else "no token given"
    if problem:
        print(f"  {problem}; remote control stays off")
        return 1
    print(f"  GitHub token OK: it can write to {args.repo} and start its workflows")
    env = {"GITHUB_TOKEN": {"type": "secret_text", "value": gh_token},
           "GITHUB_REPO": {"type": "plain_text", "value": args.repo},
           "CF_ACCESS_TEAM_DOMAIN": {"type": "plain_text", "value": team},
           "CF_ACCESS_AUD": {"type": "plain_text", "value": app["aud"]},
           "DASHBOARD_HOST": {"type": "plain_text", "value": domain},
           "ALLOWED_EMAILS": {"type": "plain_text", "value": ",".join(emails)}}
    code, data = cf.call("PATCH", f"/accounts/{a}/pages/projects/{args.project}",
                         {"deployment_configs": {"production": {"env_vars": env}}})
    if code != 200:
        print(f"  could not save the Pages settings: {errors(data)}")
        return 1
    print(f"  Pages settings saved: {', '.join(env)}")
    record_setup(domain, sorted(env), len(emails))
    print("  " + deploy_wake(cf, a, gh_token, args.repo))
    code, data = cf.call("GET", f"/accounts/{a}/pages/projects/{args.project}/deployments?env=production&per_page=1")
    latest = first(data)[0]["id"] if code == 200 and first(data) else None
    if latest:
        code, data = cf.call("POST", f"/accounts/{a}/pages/projects/{args.project}/deployments/{latest}/retry")
        print("  redeploy started (about a minute)" if code in (200, 201) else f"  redeploy failed ({errors(data)}); the next data commit redeploys anyway")
    try:
        r = requests.get(f"https://{domain}/api/session", allow_redirects=False, timeout=20)
        locked = r.status_code in (302, 303, 401, 403) or "cloudflareaccess.com" in r.headers.get("location", "")
        print(f"  check: the dashboard {'now asks for a login' if locked else f'still answers without a login (HTTP {r.status_code}); give Access a minute'}")
    except requests.RequestException:
        pass
    print(f"\nOpen https://{domain}, sign in with the code Cloudflare emails you, and the buttons work.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
