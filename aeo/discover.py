"""robots.txt, sitemaps and llms.txt: what a site tells crawlers and answer engines about itself."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

from .config import Site, norm_url
from .http import AI_TOKENS, RETRIEVAL_TOKENS, ROBOTS_TOKENS, fetch


# ---------------- robots.txt ----------------

@dataclass
class Robots:
    text: str = ""
    status: int = 0
    groups: list[tuple[list[str], list[tuple[str, str]]]] = field(default_factory=list)  # ([agents], [(allow|disallow, path)])
    sitemaps: list[str] = field(default_factory=list)

    def rules_for(self, token: str) -> list[tuple[str, str]]:
        """Rules of the most specific group matching `token` (falls back to `*`)."""
        token_l = token.lower()
        specific = [rules for agents, rules in self.groups if any(a.lower() == token_l for a in agents)]
        if specific:
            return [r for rules in specific for r in rules]
        return [r for agents, rules in self.groups if "*" in agents for r in rules]

    def allowed(self, token: str, path: str = "/") -> bool:
        """Google-style longest-match evaluation; ties go to allow."""
        best_len, verdict = -1, True
        for kind, pattern in self.rules_for(token):
            if kind == "disallow" and pattern == "":
                continue
            if _robots_match(pattern, path):
                length = len(pattern)
                if length > best_len or (length == best_len and kind == "allow"):
                    best_len, verdict = length, kind == "allow"
        return verdict

    def matrix(self, path: str = "/") -> dict[str, bool]:
        return {t: self.allowed(t, path) for t in ROBOTS_TOKENS}

    def blocked_ai(self, path: str = "/") -> list[str]:
        return [t for t in AI_TOKENS if not self.allowed(t, path)]

    def blocked_retrieval(self, path: str = "/") -> list[str]:
        return [t for t in RETRIEVAL_TOKENS if not self.allowed(t, path)]


def _robots_match(pattern: str, path: str) -> bool:
    regex = re.escape(pattern).replace(r"\*", ".*")
    if regex.endswith(r"\$"):
        regex = regex[:-2] + "$"
    return re.match(regex, path) is not None


def parse_robots(text: str, status: int = 200) -> Robots:
    robots = Robots(text=text, status=status)
    agents: list[str] = []
    rules: list[tuple[str, str]] = []
    last_was_agent = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            if not last_was_agent and agents:
                robots.groups.append((agents, rules))
                agents, rules = [], []
            agents.append(value)
            last_was_agent = True
        elif key in ("allow", "disallow"):
            rules.append((key, value))
            last_was_agent = False
        elif key == "sitemap":
            robots.sitemaps.append(value)
        else:
            last_was_agent = False
    if agents:
        robots.groups.append((agents, rules))
    return robots


def read_robots(site: Site) -> Robots:
    r = fetch(f"https://{site.domain}/robots.txt", tries=2)
    if r.status == 200 and "<html" not in r.text[:500].lower():
        return parse_robots(r.text, r.status)
    return Robots(status=r.status)  # 4xx means "everything allowed"


# ---------------- sitemaps ----------------

@dataclass
class SitemapEntry:
    url: str
    lastmod: str = ""
    sitemap: str = ""


def parse_sitemap(xml_text: str) -> tuple[list[str], list[SitemapEntry]]:
    """Return (child sitemaps, page entries) from a sitemap or sitemap index."""
    try:
        root = ET.fromstring(xml_text.strip().encode("utf-8", "ignore"))
    except ET.ParseError:
        return [], []
    children, pages = [], []
    for el in root:
        kind = el.tag.rsplit("}", 1)[-1]
        vals = {c.tag.rsplit("}", 1)[-1]: (c.text or "").strip() for c in el}
        loc = vals.get("loc")
        if not loc:
            continue
        if kind == "sitemap":
            children.append(loc)
        else:
            pages.append(SitemapEntry(url=loc, lastmod=vals.get("lastmod", "")))
    return children, pages


def sitemap_roots(site: Site, robots: Robots | None = None) -> list[str]:
    if site.sitemaps:
        return list(site.sitemaps)
    robots = robots or read_robots(site)
    roots = [urljoin(site.home, u) for u in robots.sitemaps]
    if not roots:
        roots = [site.abs(p) for p in ("sitemap_index.xml", "sitemap.xml", "sitemap-index.xml", "wp-sitemap.xml")]
    return list(dict.fromkeys(roots))


def read_sitemaps(site: Site, robots: Robots | None = None, cap: int = 20000, failures: list | None = None) -> dict[str, SitemapEntry]:
    """Every page URL in the site's sitemaps (child sitemaps followed), keyed by URL. Child sitemaps that could not
    be read are appended to `failures` (and "(no sitemap)" when nothing was read), so callers can tell a partial
    read from a real change."""
    skip = re.compile(site.skip_sitemaps) if site.skip_sitemaps else None
    queue, seen, found = sitemap_roots(site, robots), set(), {}
    child_maps: set[str] = set()
    tried_alt = False
    while queue and len(found) < cap:
        sm = queue.pop(0)
        if sm in seen or (skip and skip.search(sm)):
            continue
        seen.add(sm)
        r = fetch(sm, tries=2)
        if r.status != 200:
            if failures is not None and sm in child_maps:
                failures.append(sm)
            # Some platforms serve /sitemap-index.xml rather than /sitemap.xml: try both.
            if not tried_alt and sm.rstrip("/").endswith(("sitemap.xml", "sitemap-index.xml")):
                tried_alt = True
                alt = sm.replace("sitemap.xml", "sitemap-index.xml") if sm.endswith("sitemap.xml") else sm.replace("sitemap-index.xml", "sitemap.xml")
                queue.append(alt)
            continue
        children, pages = parse_sitemap(r.text)
        child_maps.update(children)
        queue.extend(children)
        for entry in pages:
            entry.sitemap = sm
            found.setdefault(entry.url, entry)
    if failures is not None and not found:
        failures.append("(no sitemap)")
    return found


# ---------------- llms.txt ----------------

@dataclass
class LlmsTxt:
    url: str
    status: int = 0
    title: str = ""
    summary: str = ""
    links: list[tuple[str, str]] = field(default_factory=list)   # (title, url)
    sections: list[str] = field(default_factory=list)
    text: str = ""

    @property
    def urls(self) -> set[str]:
        return {norm_url(u) for _, u in self.links}


_LINK = re.compile(r"\[([^\]]*)\]\((https?://[^)\s]+)\)")
_BARE = re.compile(r"https?://[^\s)>\]\"'`]+")


def parse_llms(text: str, url: str = "", status: int = 200) -> LlmsTxt:
    out = LlmsTxt(url=url, status=status, text=text)
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("# ") and not out.title:
            out.title = s[2:].strip()
        elif s.startswith("> ") and not out.summary:
            out.summary = s[2:].strip()
        elif s.startswith("## "):
            out.sections.append(s[3:].strip())
        found = _LINK.findall(s)
        for title, link in found:
            out.links.append((title.strip(), link.strip()))
        if not found:  # many llms.txt files list "Title: https://..." without markdown links
            for link in _BARE.findall(s):
                title = s.split(link)[0].strip(" -–—:*>").strip()
                out.links.append((title, link.rstrip(".,;")))
    return out


def read_llms(site: Site) -> list[LlmsTxt]:
    urls = site.llms_txt_urls or [site.abs("llms.txt"), site.abs("llms-full.txt")]
    out = []
    for u in urls:
        r = fetch(u, tries=2)
        if r.status == 200 and "<html" not in r.text[:300].lower():
            out.append(parse_llms(r.text, r.final_url or u, r.status))
        elif u.endswith("llms.txt") and not u.endswith("llms-full.txt"):
            out.append(LlmsTxt(url=u, status=r.status or 0))
    return out


def same_site(url: str, site: Site) -> bool:
    return site.owns(urlsplit(url).netloc)
