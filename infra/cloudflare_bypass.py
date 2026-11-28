"""Let the AEO engine's crawler check past Cloudflare bot challenges on the portfolio's own zones.

Adds (or updates) one WAF custom rule per zone, placed first: requests whose X-AEO-Engine header
equals the AEO_BYPASS_TOKEN skip the remaining custom rules, rate limiting, managed rules, the
legacy security-level/browser-integrity checks and, on Pro and above, Super Bot Fight Mode. Only
requests carrying the secret token match. The engine sends the header to these domains only.

Usage (PowerShell), with a Cloudflare API token that has Zone > Zone > Read and Zone > WAF > Edit
(add Zone > Bot Management > Read to see the Bot Fight Mode status):

    $env:CLOUDFLARE_API_TOKEN = "<your Cloudflare API token>"
    .venv\\Scripts\\python.exe infra\\cloudflare_bypass.py            # show what would change
    .venv\\Scripts\\python.exe infra\\cloudflare_bypass.py --apply    # add / update the rule
    .venv\\Scripts\\python.exe infra\\cloudflare_bypass.py --remove   # take the rule out again

The bypass token is read from .secrets/aeo-bypass-token (git-ignored) or $env:AEO_BYPASS_TOKEN,
and must match the repository's AEO_BYPASS_TOKEN secret. Neither token is ever printed.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from aeo.config import load  # noqa: E402

API = "https://api.cloudflare.com/client/v4"
PHASE = "http_request_firewall_custom"
DESCRIPTION = "AEO engine: let the crawler check past bot challenges (header x-aeo-engine)"
PRODUCTS = ["bic", "hot", "securityLevel", "uaBlock", "zoneLockdown"]


class CF:
    def __init__(self, token: str):
        self.s = requests.Session()
        self.s.headers.update({"Authorization": f"Bearer {token}", "Content-Type": "application/json"})

    def call(self, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        r = self.s.request(method, API + path, json=body, timeout=30)
        try:
            data = r.json()
        except ValueError:
            data = {}
        return r.status_code, data


def errors(data: dict) -> str:
    return "; ".join(e.get("message", "") for e in data.get("errors", []) or []) or "no detail"


def find_zone(cf: CF, domain: str) -> dict | None:
    labels = domain.lower().removeprefix("www.").split(".")
    for i in range(len(labels) - 1):
        code, data = cf.call("GET", f"/zones?name={'.'.join(labels[i:])}")
        if code == 200 and data.get("result"):
            return data["result"][0]
    return None


def rule_body(token: str, paid: bool, level: int) -> dict:
    """level 0 = everything this plan can skip; 1 and 2 are narrower fallbacks if the API refuses."""
    params: dict = {"ruleset": "current"}
    if level <= 1:
        params["phases"] = ["http_ratelimit", "http_request_firewall_managed"] + (["http_request_sbfm"] if paid else [])
    if level == 0:
        params["products"] = PRODUCTS
    return {"description": DESCRIPTION, "action": "skip", "action_parameters": params,
            "expression": f'(http.request.headers["x-aeo-engine"][0] eq "{token}")', "logging": {"enabled": True}}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--apply", action="store_true", help="add or update the rule")
    ap.add_argument("--remove", action="store_true", help="delete the rule")
    ap.add_argument("--site", nargs="*", help="limit to these domains")
    args = ap.parse_args(argv)

    cf_token = os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
    if not cf_token:
        print("Set $env:CLOUDFLARE_API_TOKEN first (Zone > Zone > Read, Zone > WAF > Edit).")
        return 2
    tfile = ROOT / ".secrets" / "aeo-bypass-token"
    token = os.environ.get("AEO_BYPASS_TOKEN", "").strip() or (tfile.read_text(encoding="utf-8").strip() if tfile.exists() else "")
    if not token and not args.remove:
        print(f"No bypass token: put it in {tfile} or $env:AEO_BYPASS_TOKEN (the same value as the GitHub secret).")
        return 2

    cf = CF(cf_token)
    cfg = load(ROOT / "sites.yaml")
    domains = [s.domain for s in cfg.sites if not args.site or s.domain in args.site]
    seen, failed = set(), 0
    mode = "remove" if args.remove else "apply" if args.apply else "dry run"
    print(f"Cloudflare bypass rule — {mode}\n")
    for domain in domains:
        zone = find_zone(cf, domain)
        if not zone:
            print(f"{domain:34} no Cloudflare zone this token can read")
            failed += 1
            continue
        if zone["id"] in seen:
            continue
        seen.add(zone["id"])
        zid, plan = zone["id"], (zone.get("plan") or {})
        paid = (plan.get("legacy_id") or "free") != "free"
        code, bm = cf.call("GET", f"/zones/{zid}/bot_management")
        fight = (bm.get("result") or {}).get("fight_mode") if code == 200 else None
        bfm = "on" if fight else "off" if fight is False else "unknown"
        head = f"{zone['name']:34} {plan.get('name', '?'):18} Bot Fight Mode {bfm:7}"

        code, ep = cf.call("GET", f"/zones/{zid}/rulesets/phases/{PHASE}/entrypoint")
        if code not in (200, 404):
            print(f"{head} cannot read custom rules: {errors(ep)}")
            failed += 1
            continue
        ruleset = ep.get("result") if code == 200 else None
        rules = (ruleset or {}).get("rules", []) or []
        mine = next((r for r in rules if r.get("description") == DESCRIPTION), None)
        note = " · Free plan Bot Fight Mode cannot be skipped by any rule: this site stays unverifiable from GitHub" if fight and not paid else ""

        if args.remove:
            if not mine:
                print(f"{head} no rule to remove")
                continue
            code, data = cf.call("DELETE", f"/zones/{zid}/rulesets/{ruleset['id']}/rules/{mine['id']}")
            print(f"{head} {'rule removed' if code == 200 else 'remove failed: ' + errors(data)}")
            failed += code != 200
            continue

        first = bool(rules) and rules[0].get("id") == (mine or {}).get("id")
        want = rule_body(token, paid, 0)
        current = mine and mine.get("expression") == want["expression"] and first
        if not args.apply:
            state = "rule in place" if current else "would update the rule" if mine else "would add the rule first"
            print(f"{head} {state} ({len(rules)} custom rules now){note}")
            continue
        if current:
            print(f"{head} rule already in place{note}")
            continue
        for level in (0, 1, 2):
            body = rule_body(token, paid, level)
            if ruleset is None:
                code, data = cf.call("PUT", f"/zones/{zid}/rulesets/phases/{PHASE}/entrypoint", {"rules": [body]})
            elif mine:
                code, data = cf.call("PATCH", f"/zones/{zid}/rulesets/{ruleset['id']}/rules/{mine['id']}", {**body, "position": {"before": ""}})
            else:
                code, data = cf.call("POST", f"/zones/{zid}/rulesets/{ruleset['id']}/rules", {**body, "position": {"before": ""}})
            if code == 200:
                scope = ["custom rules, rate limiting, managed rules, legacy checks" + (", Super Bot Fight Mode" if paid else ""),
                         "custom rules, rate limiting, managed rules" + (", Super Bot Fight Mode" if paid else ""),
                         "custom rules only"][level]
                print(f"{head} rule {'updated' if mine else 'added'} first; skips {scope}{note}")
                break
            last = errors(data)
        else:
            print(f"{head} failed: {last}")
            failed += 1
    if not args.apply and not args.remove:
        print("\nNothing changed. Run again with --apply to add or update the rule.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
