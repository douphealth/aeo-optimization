"""Load sites.yaml into plain dataclasses.

One file describes the whole portfolio: the sites, the AI answer engines to measure, the
Claude model that drafts fixes, budgets and what the engine may change on its own.
"""
from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import yaml

# sites.yaml `ai: {provider: ...}`: "none" = the owner decided not to use any AI provider (2026-12-09): no answer
# engine is asked, nothing is drafted, and no AI key is ever shown as a step, gap or to-do, even when one is set.
# "auto" (the default when the block is missing) = use whichever provider keys are set.
# "custom" (v20, C29.F) = bring your own key: one OpenAI-compatible endpoint (ai.custom in sites.yaml, the key only in
# the environment variable it names), off unless the owner sets it; no other provider is asked then.
AI_PROVIDERS = ("auto", "none", "custom")


@dataclass
class Engine:
    """An AI answer engine the tracker asks the panel questions."""
    name: str
    provider: str           # openai | perplexity | gemini | anthropic
    model: str
    enabled: bool = True

    @property
    def key_env(self) -> str:
        return {"openai": "OPENAI_API_KEY", "perplexity": "PERPLEXITY_API_KEY",
                "gemini": "GEMINI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}.get(self.provider, "")

    @property
    def available(self) -> bool:
        if not self.enabled:
            return False
        from . import llm
        if llm.ai_off() or llm.custom_active():   # ai.provider none, or custom (drafting only): env keys do not count
            return False
        if self.provider == "gemini" and os.environ.get("GOOGLE_API_KEY"):
            return True
        return bool(os.environ.get(self.key_env, "").strip())


@dataclass
class Site:
    domain: str
    name: str = ""
    brand_names: list[str] = field(default_factory=list)
    brand_exclusions: list[str] = field(default_factory=list)
    owned_domains: list[str] = field(default_factory=list)
    topics: list[str] = field(default_factory=list)
    competitors: list[str] = field(default_factory=list)     # names or domains; more are discovered from citations
    questions: list[str] = field(default_factory=list)       # seed panel questions (GSC questions are added for you)
    sitemaps: list[str] = field(default_factory=list)        # empty = read robots.txt, then the usual WordPress paths
    llms_txt_urls: list[str] = field(default_factory=list)   # empty = https://<domain>/llms.txt (+ llms-full.txt)
    page_sections: list[str] = field(default_factory=list)   # path prefixes for the crawler page set; empty = all
    critical_pages: list[str] = field(default_factory=lambda: ["/"])
    max_pages: int = 250
    concurrency: int = 4
    skip_sitemaps: str = ""
    gsc_property: str = ""
    ga4_properties: list[str] = field(default_factory=list)
    # "primary": AI referrals come from the first readable property, the others are only reported; "separate": the
    # properties measure separate streams (different hosts or apps), so their sessions are added together
    ga4_streams: str = "primary"
    bing_site: str = ""
    wordpress: bool = True
    auto_fix: list[str] | None = None        # None = the portfolio default
    max_fixes_per_run: int = 25
    fix_pause: float = 2.0
    entity: dict = field(default_factory=dict)               # canonical facts: description, category, founder, ...
    public_profiles: list[str] = field(default_factory=list)
    subreddits: list[str] = field(default_factory=list)
    submit_to_index: bool | None = None
    inspect_per_day: int = 300               # URL Inspection API checks per day (Google's quota: 2,000)
    value_per_visit: float | None = None     # revenue per organic visit (e.g. RPM / 1000); None = value in clicks only
    brand_terms: list[str] = field(default_factory=list)     # extra brand spellings kept out of CTR/page-1 lists
    non_substantive_daily_cap: int | None = None  # None = the portfolio default
    comparisons_used: list[str] = field(default_factory=list)  # products or services the owner has used first-hand

    def __post_init__(self):
        self.domain = self.domain.lower().strip().removeprefix("www.")
        self.name = self.name or self.domain
        if not self.brand_names:
            self.brand_names = [self.name, self.domain]
        if self.domain not in self.owned_domains:
            self.owned_domains = [self.domain, *self.owned_domains]
        if self.non_substantive_daily_cap is not None:
            self.non_substantive_daily_cap = _count(self.non_substantive_daily_cap, f"{self.domain}: non_substantive_daily_cap")
        if self.value_per_visit is not None:
            if (isinstance(self.value_per_visit, bool) or not isinstance(self.value_per_visit, (int, float))
                    or not math.isfinite(self.value_per_visit) or self.value_per_visit < 0):
                raise ValueError(f"{self.domain}: value_per_visit must be a finite nonnegative revenue per organic visit")
        self.comparisons_used = _names(self.comparisons_used, f"{self.domain}: comparisons_used")
        if self.ga4_streams not in ("primary", "separate"):
            raise ValueError(f"{self.domain}: ga4_streams must be \"primary\" or \"separate\", not {self.ga4_streams!r}")

    @property
    def home(self) -> str:
        return f"https://{self.domain}/"

    @property
    def slug(self) -> str:
        return re.sub(r"[^a-z0-9]+", "-", self.domain).strip("-")

    def owns(self, url_or_host: str) -> bool:
        host = urlsplit(url_or_host).netloc if "//" in url_or_host else url_or_host
        host = host.lower().split(":")[0].removeprefix("www.")
        return any(host == d or host.endswith("." + d) for d in self.owned_domains)

    def abs(self, path_or_url: str) -> str:
        if path_or_url.startswith("http"):
            return path_or_url
        return f"https://{self.domain}/{path_or_url.lstrip('/')}"


@dataclass
class Config:
    sites: list[Site]
    engines: list[Engine] = field(default_factory=list)
    repository: str = ""
    timezone: str = "UTC"
    owner: str = "owner"
    search_data_repo: str = ""
    drafting_model: str = "claude-opus-5-5"
    drafting_effort: str = "medium"
    max_drafts_per_run: int = 40
    daily_answer_budget: int = 160
    questions_per_site: int = 20
    auto_fix: list[str] = field(default_factory=list)
    submit_to_index: bool = False
    non_substantive_daily_cap: int = 5
    user_agent: str = "Mozilla/5.0 (compatible; AEO-Engine/1.0; +https://github.com/douphealth/aeo-optimization)"
    raw: dict = field(default_factory=dict)
    ai_provider: str = "auto"           # sites.yaml ai.provider (AI_PROVIDERS)
    ai_decision: str = ""               # sites.yaml ai.decision: who decided and when, shown with "not used"
    ai_custom: dict = field(default_factory=dict)   # sites.yaml ai.custom (provider custom only): model, endpoint, key_env, ...

    @property
    def ai_off(self) -> bool:
        """The owner decided not to use any AI provider (ai.provider: none): AI steps skip, nothing asks for a key."""
        return self.ai_provider == "none"

    def ai_record(self) -> dict:
        """What the doctor's record and the dashboard show about AI: {"provider", "off", "label", "decision"}."""
        return {"provider": self.ai_provider, "off": self.ai_off, "decision": self.ai_decision,
                "label": "not used (owner decision)" if self.ai_off else ""}

    def site(self, domain: str) -> Site:
        domain = domain.lower().removeprefix("www.")
        for s in self.sites:
            if s.domain == domain:
                return s
        raise KeyError(f"{domain} is not in sites.yaml")

    def select(self, only: str | list[str] | None) -> list[Site]:
        if not only:
            return list(self.sites)
        wanted = [only] if isinstance(only, str) else list(only)
        return [self.site(d) for d in wanted]

    def fixes_for(self, site: Site) -> list[str]:
        return list(site.auto_fix if site.auto_fix is not None else self.auto_fix)

    def submit_for(self, site: Site) -> bool:
        return self.submit_to_index if site.submit_to_index is None else bool(site.submit_to_index)

    def daily_cap_for(self, site: Site) -> int:
        """Non-substantive fixes (markup, links, rel) that may move a post's modified date per site per day, on
        sites without the AEO helper; with it they keep the date and this cap does not apply."""
        return self.non_substantive_daily_cap if site.non_substantive_daily_cap is None else site.non_substantive_daily_cap

    @property
    def live_engines(self) -> list[Engine]:
        if self.ai_off:
            return []
        return [e for e in self.engines if e.available]


SITE_FIELDS = set(Site.__dataclass_fields__)


def load(path: str | Path = "sites.yaml") -> Config:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    defaults = raw.get("defaults", {}) or {}
    sites = []
    for entry in raw.get("sites", []):
        merged = {**defaults, **entry}
        unknown = set(merged) - SITE_FIELDS
        if unknown:
            raise ValueError(f"{entry.get('domain')}: unknown keys in sites.yaml: {sorted(unknown)}")
        sites.append(Site(**merged))
    engines = [Engine(name=name, **(spec or {})) for name, spec in (raw.get("engines") or {}).items()]
    answers = raw.get("answers", {}) or {}
    drafting = raw.get("drafting", {}) or {}
    ai = raw.get("ai") or {}
    if not isinstance(ai, dict):
        raise ValueError("ai in sites.yaml must be a mapping such as {provider: none}")
    provider = str(ai.get("provider") or "auto").strip().lower()
    if provider not in AI_PROVIDERS:
        raise ValueError(f"ai.provider in sites.yaml must be one of {', '.join(AI_PROVIDERS)}, not {ai.get('provider')!r}")
    return Config(
        sites=sites,
        engines=engines,
        repository=str(raw.get("repository") or ""),
        timezone=str(raw.get("timezone") or "UTC"),
        owner=str(raw.get("owner") or "owner"),
        search_data_repo=str(raw.get("search_data_repo") or ""),
        drafting_model=str(drafting.get("model") or "claude-opus-5-5"),
        drafting_effort=str(drafting.get("effort") or "medium"),
        max_drafts_per_run=int(drafting.get("max_drafts_per_run", 40)),
        daily_answer_budget=int(answers.get("daily_budget", 160)),
        questions_per_site=int(answers.get("questions_per_site", 20)),
        auto_fix=list(raw.get("auto_fix") or []),
        submit_to_index=bool(raw.get("submit_to_index", False)),
        non_substantive_daily_cap=_count(raw.get("non_substantive_daily_cap", 5), "non_substantive_daily_cap"),
        raw=raw,
        ai_provider=provider,
        ai_decision=str(ai.get("decision") or "").strip(),
        ai_custom=_custom_ai(ai) if provider == "custom" else {},
    )


def _custom_ai(ai: dict) -> dict:
    """ai.custom of sites.yaml, checked (v20, C29.F). The key itself is never in sites.yaml: only the name of the
    environment variable that holds it."""
    c = ai.get("custom") or {}
    if not isinstance(c, dict) or not c.get("endpoint") or not c.get("model"):
        raise ValueError("ai.provider custom needs ai.custom with endpoint and model")
    if any(k in c for k in ("key", "api_key", "token")):
        raise ValueError("ai.custom must not hold a key: name its environment variable in key_env")
    key_env = str(c.get("key_env") or "AEO_AI_KEY")
    if not re.fullmatch(r"[A-Z][A-Z0-9_]{1,63}", key_env):
        raise ValueError("ai.custom.key_env must be an environment variable name such as AEO_AI_KEY")
    return {"endpoint": str(c["endpoint"]).strip(), "model": str(c["model"]).strip(), "key_env": key_env,
            "monthly_token_budget": _count(c.get("monthly_token_budget", 200000), "ai.custom.monthly_token_budget"),
            "monthly_call_budget": _count(c.get("monthly_call_budget", 500), "ai.custom.monthly_call_budget"),
            "local_runner": bool(c.get("local_runner", False)),
            "timeout_s": _count(c.get("timeout_s", 120), "ai.custom.timeout_s")}


def _count(value, what: str) -> int:
    """A whole number of 0 or more from sites.yaml; anything else stops the load with the key's name."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{what} in sites.yaml must be a whole number of 0 or more, not {value!r}")
    return value


def _names(value, what: str) -> list[str]:
    """A list of non-empty names from sites.yaml (null counts as empty)."""
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise ValueError(f"{what} in sites.yaml must be a list of names")
    return [v.strip() for v in value]


def norm_url(url: str) -> str:
    """Join key for a page: host without www, path without trailing slash, no query or fragment."""
    parts = urlsplit(url.strip())
    host = parts.netloc.lower().removeprefix("www.")
    return f"{host}{parts.path.rstrip('/')}"


def exact_key(url: str) -> str:
    """Key for one exact address: scheme, host (www kept), path exactly as written (WordPress answers /a with a
    redirect to /a/), query.
    Unlike norm_url, http:// and www variants stay separate, so a redirecting variant is never
    mistaken for the page it redirects to."""
    p = urlsplit(url.strip())
    return f"{p.scheme.lower()}://{(p.hostname or '').lower()}{p.path or '/'}" + (f"?{p.query}" if p.query else "")


_TRACKING = re.compile(r"^(utm_|trk|fbclid|gclid|mc_|ref$|ref_src)")


def clean_url(url: str) -> str:
    """Normalise a cited URL for comparisons: no www, no trailing slash, no tracking parameters."""
    parts = urlsplit(url.strip())
    query = "&".join(q for q in parts.query.split("&") if q and not _TRACKING.match(q.split("=")[0]))
    host = parts.netloc.lower().removeprefix("www.")
    path = parts.path.rstrip("/")
    return f"{host}{path}" + (f"?{query}" if query else "")


def host_of(url: str) -> str:
    return urlsplit(url if "//" in url else f"//{url}").netloc.lower().split(":")[0].removeprefix("www.")
