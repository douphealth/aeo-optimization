"""Load sites.yaml into plain dataclasses.

One file describes the whole portfolio: the sites, the AI answer engines to measure, the
Claude model that drafts fixes, budgets and what the engine may change on its own.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import yaml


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

    def __post_init__(self):
        self.domain = self.domain.lower().strip().removeprefix("www.")
        self.name = self.name or self.domain
        if not self.brand_names:
            self.brand_names = [self.name, self.domain]
        if self.domain not in self.owned_domains:
            self.owned_domains = [self.domain, *self.owned_domains]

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
    user_agent: str = "Mozilla/5.0 (compatible; AEO-Engine/1.0; +https://github.com/douphealth/aeo-optimization)"
    raw: dict = field(default_factory=dict)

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

    @property
    def live_engines(self) -> list[Engine]:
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
        raw=raw,
    )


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
