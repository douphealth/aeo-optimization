"""Generators: llms.txt / llms-full.txt and JSON-LD drafts, built from the latest page audit.

Output goes to generated/<domain>/ (committed), where infra/llms-worker.js can serve it live:
  llms.txt         the site's map for answer engines other than Google, best pages first
  llms-full.txt    the same plus each page's opening answer
  schema/organization.json  Organization + WebSite from sites.yaml `entity:`

llms.txt is for non-Google engines: Google Search ignores it, and it neither helps nor harms there
(https://developers.google.com/search/docs/fundamentals/ai-optimization-guide). It states only what sites.yaml
says about the site, never claims about it. No FAQPage drafts: Google stopped showing FAQ rich results on
2026-05-07 (https://developers.google.com/search/updates).
"""
from __future__ import annotations

import json
import re
from urllib.parse import urlsplit

from .. import store
from ..config import Site, norm_url
from ..discover import read_llms
from . import Ctx


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").replace("[", "(").replace("]", ")")).strip()


def llms_txt(site: Site, rows: list[dict], full: bool = False, limit: int = 400) -> str:
    home = next((r for r in rows if r.get("kind") == "home"), {})
    summary = site.entity.get("description") or home.get("meta_description") or f"{site.name}: guides about {', '.join(site.topics)}."
    pages = [r for r in rows if r.get("status") == 200 and r.get("kind") in ("article", "page") and r.get("score", 0) > 0
             and not any(i["code"] == "noindex" for i in r.get("issues", []))]
    pages.sort(key=lambda r: (-(r.get("demand") or 0), r["url"]))
    top, rest = pages[:15], pages[15:limit]
    out = [f"# {site.brand_names[0]}", "", f"> {_clean(summary)}", ""]
    if site.topics:            # what sites.yaml says, not a claim about the content's quality or freshness
        out += [f"Topics: {', '.join(site.topics)}.", ""]

    def item(r):
        desc = _clean(r.get("meta_description") or r.get("question") or "")
        line = f"- [{_clean(r.get('title') or r.get('h1') or r['url'])}]({r['url']})" + (f": {desc}" if desc else "")
        if full and r.get("intro"):
            line += f"\n  {_clean(r['intro'])[:700]}"
        return line

    if top:
        out += ["## Start here", ""] + [item(r) for r in top] + [""]
    groups: dict[str, list[dict]] = {}
    for r in rest:
        seg = urlsplit(r["url"]).path.strip("/").split("/")
        key = seg[0].replace("-", " ").title() if len(seg) > 1 else "Guides"
        groups.setdefault(key, []).append(r)
    for key in sorted(groups, key=lambda k: (k != "Guides", k)):
        out += [f"## {key}", ""] + [item(r) for r in groups[key]] + [""]
    about = [r for r in rows if re.search(r"/(about|contact|privacy|editorial)", urlsplit(r["url"]).path)]
    if about:
        out += ["## Optional", ""] + [item(r) for r in about[:5]] + [""]
    return "\n".join(out).rstrip() + "\n"


def faq_jsonld(url: str, pairs: list[dict]) -> dict:
    return {"@context": "https://schema.org", "@type": "FAQPage", "@id": f"{url}#aeo-faq",
            "mainEntity": [{"@type": "Question", "name": p["q"], "acceptedAnswer": {"@type": "Answer", "text": p["a"]}} for p in pairs]}


def org_jsonld(site: Site) -> list[dict]:
    e = site.entity or {}
    org = {"@context": "https://schema.org", "@type": "Organization", "@id": f"{site.home}#organization", "name": site.brand_names[0], "url": site.home}
    if e.get("description"):
        org["description"] = e["description"]
    if e.get("logo"):
        org["logo"] = e["logo"]
    if site.public_profiles:
        org["sameAs"] = site.public_profiles
    if e.get("founder"):
        org["founder"] = {"@type": "Person", "name": e["founder"]}
    web = {"@context": "https://schema.org", "@type": "WebSite", "@id": f"{site.home}#website", "name": site.brand_names[0], "url": site.home,
           "publisher": {"@id": f"{site.home}#organization"}}
    return [org, web]


def article_jsonld(url: str, pf, site: Site) -> dict:
    """Article/BlogPosting JSON-LD from the page's own fields only (v17, a prepared patch: the engine writes none):
    headline (title or H1), dates, author, image and the publisher's @id. A field the page lacks is left out."""
    h1 = next((t for lvl, t in (pf.headings or []) if lvl == 1), "")
    out = {"@context": "https://schema.org", "@type": "BlogPosting", "@id": f"{url}#article", "mainEntityOfPage": url,
           "headline": _clean(h1 or pf.title)[:110], "publisher": {"@id": f"{site.home}#organization"}}
    if pf.published:
        out["datePublished"] = pf.published
    if pf.modified:
        out["dateModified"] = pf.modified
    if pf.author:
        out["author"] = {"@type": "Person", "name": pf.author}
    if pf.og_image:
        out["image"] = pf.og_image
    return out


def run(ctx: Ctx, site: Site) -> dict:
    rows = list((store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}).values())
    if not rows:
        store.log_run("generate", site.domain, "no page audit yet", ctx.day)
        return {"pages": 0}
    out = store.path("generated", site.domain)
    store.write_text(out / "llms.txt", llms_txt(site, rows))
    store.write_text(out / "llms-full.txt", llms_txt(site, rows, full=True, limit=150))
    # earlier runs wrote FAQPage drafts here; FAQ rich results ended 2026-05-07, so only the organization file stays
    schema_dir = out / "schema"
    if schema_dir.exists():
        for old in schema_dir.glob("*.json"):
            old.unlink()
    store.write_text(out / "schema" / "organization.json", json.dumps(org_jsonld(site), indent=1, ensure_ascii=False) + "\n")
    live = next((l for l in read_llms(site) if l.status == 200 and l.url.endswith("llms.txt")), None)
    listed = {norm_url(r["url"]) for r in rows if r.get("kind") in ("article", "page") and r.get("status") == 200}
    missing = len(listed - live.urls) if live else len(listed)
    store.log_run("generate", site.domain, f"llms.txt (for answer engines other than Google; Google Search ignores it) with {len(listed)} "
                  f"pages ({missing} missing from the live file)", ctx.day)
    return {"pages": len(listed), "missing_live": missing, "llms_txt_for": "non-Google engines (Google Search ignores llms.txt)"}
