"""AI visibility without any AI provider key: GA4 AI-referral sessions per landing page, joined to what Google's URL
Inspection, the crawler and the audit already stored. Read by aeo/modules/geo.py (data/geo/<domain>.json
`ai_visibility`, docs/engine-contracts.md B) and aeo/modules/lost_citation.py (the lost AI landing page alert).

Small numbers stay small: the whole portfolio gets under 100 AI-assistant sessions a month, so every threshold here is
explicit, and a period under TOO_FEW sessions is reported as "too_few", never as a trend.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, timedelta
from urllib.parse import urlsplit

from . import searchdata, store
from .config import Site, norm_url
from .discover import parse_robots
from .http import RETRIEVAL_TOKENS

PERIOD_DAYS = 28             # the measured period and the prior one
TOO_FEW = 10                 # AI sessions in the period under which nothing is compared
LOSS_RECENT_DAYS = 14        # a lost AI landing page: no AI session in the last 14 days of data ...
LOSS_PRIOR_DAYS = 28         # ... after at least LOSS_PRIOR_MIN in the 28 days before them
LOSS_PRIOR_MIN = 4
AI_SEARCH_TOKENS = tuple(t for t in RETRIEVAL_TOKENS if t != "Googlebot")   # robots.txt tokens of AI search fetchers


def _d(v) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def _n(v) -> int:
    try:
        return int(float(v or 0))
    except (TypeError, ValueError):
        return 0


def landing_url(site: Site, landing: str) -> str | None:
    landing = str(landing or "").strip()
    if not landing or landing.startswith("(not set)"):
        return None
    return landing if landing.startswith("http") else site.abs(landing)


def ai_rows(rows: list[dict]) -> list[dict]:
    return [r for r in rows if searchdata.is_ai_row(r)]


def window(cov: dict, days: int = PERIOD_DAYS, back: int = 0) -> tuple[date, date] | None:
    """The `days` ending `back` days before the coverage end, or None when the coverage does not hold all of it."""
    start, end = _d(cov.get("start")), _d(cov.get("end"))
    if not (start and end):
        return None
    w_end = end - timedelta(days=back)
    w_start = w_end - timedelta(days=days - 1)
    return (w_start, w_end) if w_start >= start else None


def sessions_in(rows: list[dict], span: tuple[date, date] | None) -> int | None:
    if span is None:
        return None
    a, b = str(span[0]), str(span[1])
    return sum(_n(r.get("sessions")) for r in rows if a <= str(r.get("date")) <= b)


def per_landing(site: Site, rows: list[dict], span: tuple[date, date]) -> dict[str, dict]:
    """norm url -> {"url", "sessions", "sources": Counter, "last"} for AI rows in the span."""
    a, b = str(span[0]), str(span[1])
    out: dict[str, dict] = {}
    for r in rows:
        d = str(r.get("date"))
        if not (a <= d <= b):
            continue
        url = landing_url(site, r.get("landing"))
        if not url:
            continue
        p = out.setdefault(norm_url(url), {"url": url, "sessions": 0, "sources": Counter(), "last": ""})
        p["sessions"] += _n(r.get("sessions"))
        p["sources"][str(r.get("source") or "")] += _n(r.get("sessions"))
        p["last"] = max(p["last"], d)
    return out


class PageFacts:
    """What the engine already knows about a URL: Google's URL Inspection verdict, AI crawler access (robots.txt and the
    crawler's own GPTBot fetch next to Googlebot's), and the post's last modified date (audit)."""

    def __init__(self, site: Site, sd=None, audit_rows: dict | None = None):
        self.site = site
        self.sd = sd if sd is not None else searchdata.load(site.domain)
        self.audit = audit_rows if audit_rows is not None else {
            k: r for k, r in (store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}).items() if isinstance(r, dict)}
        rows = store.read_json(store.data("crawl", f"{site.domain}-rows.json"), {}) or {}
        self.fetches: dict[str, dict] = defaultdict(dict)
        for key, r in rows.items() if isinstance(rows, dict) else []:
            if isinstance(r, dict) and "|" in key:
                u, bot = key.rsplit("|", 1)
                self.fetches[norm_url(u)][bot] = r
        base = store.read_json(store.data("crawl", f"{site.domain}.json"), {}) or {}
        text = base.get("robots_text") if isinstance(base, dict) else None
        self.robots = parse_robots(text, int(base.get("robots_status") or 200)) if isinstance(text, str) and text.strip() else None

    def google(self, k: str) -> tuple[str, str | None, str | None]:
        """("indexed" | "not_indexed" | "unknown", Google's coverage text, the inspection date)."""
        ix = self.sd.index.get(k)
        if not ix or not ix.get("inspected"):
            return "unknown", None, None
        cov = str(ix.get("coverage") or ix.get("verdict") or "") or None
        indexed = ix.get("verdict") == "PASS" or str(cov or "").lower().startswith(("submitted and indexed", "indexed"))
        return ("indexed" if indexed else "not_indexed"), cov, str(ix.get("inspected"))[:10]

    def crawlers(self, k: str, url: str) -> tuple[bool | None, str]:
        """(can AI search fetchers read it, why). False: robots.txt blocks an AI search token for the path, or GPTBot is
        refused or gets an empty shell while Googlebot gets the page. None: no fetch on record."""
        from .modules.crawler import blocked
        path = urlsplit(url).path or "/"
        if self.robots is not None:
            shut = [t for t in AI_SEARCH_TOKENS if not self.robots.allowed(t, path)]
            if shut:
                return False, f"robots.txt blocks {', '.join(shut)}"
        gpt, goo = self.fetches.get(k, {}).get("GPTBot"), self.fetches.get(k, {}).get("Googlebot") or {}
        if gpt is None:
            st = (self.audit.get(k) or {}).get("gptbot_status")
            if st in (None, "", 0, "0"):
                return None, "no AI crawler fetch on record"
            gpt = {"status": _n(st)}
        if blocked(gpt) and not blocked(goo):
            return False, f"GPTBot got {gpt.get('status')}{' (challenge)' if gpt.get('challenge') else ''}"
        if gpt.get("status") == 200 and gpt.get("shell") and goo.get("status") == 200 and not goo.get("shell"):
            return False, "GPTBot got an empty shell"
        if gpt.get("status") == 200:
            return True, "GPTBot 200"
        return None, f"GPTBot got {gpt.get('status') or 'no answer'}"

    def last_edit(self, k: str) -> str | None:
        row = self.audit.get(k) or {}
        return str(row.get("modified") or row.get("published") or "")[:10] or None

    def note(self, k: str, url: str) -> str:
        state, cov, when = self.google(k)
        ok, why = self.crawlers(k, url)
        edit = self.last_edit(k)
        g = f"Google: {cov} ({when})" if cov else "Google: not inspected"
        return f"{g}; AI crawlers: {why}; last edit: {edit or 'unknown'}"


def landing_losses(site: Site, rows: list[dict], cov: dict) -> dict:
    """Landing pages with at least LOSS_PRIOR_MIN AI sessions in the LOSS_PRIOR_DAYS before the last LOSS_RECENT_DAYS
    of data and none in those last days. Needs coverage of all LOSS_PRIOR_DAYS + LOSS_RECENT_DAYS; otherwise
    {"status": "not_evaluable", "reason"}."""
    recent = window(cov, LOSS_RECENT_DAYS)
    prior = window(cov, LOSS_PRIOR_DAYS, back=LOSS_RECENT_DAYS)
    if not (recent and prior):
        have = ((_d(cov.get("end")) - _d(cov.get("start"))).days + 1) if _d(cov.get("start")) and _d(cov.get("end")) else 0
        return {"status": "not_evaluable", "losses": [],
                "reason": f"GA4 history covers {have} of the {LOSS_PRIOR_DAYS + LOSS_RECENT_DAYS} days the rule needs"}
    rows = ai_rows(rows)
    before, now = per_landing(site, rows, prior), per_landing(site, rows, recent)
    losses = [{"url": p["url"], "key": k, "prior": p["sessions"], "recent": 0, "last_session": p["last"],
               "sources": [s for s, _ in p["sources"].most_common(3)]}
              for k, p in before.items() if p["sessions"] >= LOSS_PRIOR_MIN and not now.get(k, {}).get("sessions")]
    losses.sort(key=lambda x: (-x["prior"], x["url"]))
    return {"status": "evaluated", "losses": losses, "prior": {"start": str(prior[0]), "end": str(prior[1])},
            "recent": {"start": str(recent[0]), "end": str(recent[1])}}
