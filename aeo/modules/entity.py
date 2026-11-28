"""Skill: AEO Entity-Consistency Audit (weekly, Thursday).

Answer engines describe a site the way its surfaces agree. This compares every owned surface and
public profile with the canonical facts in sites.yaml (`entity:`), counts brand-name variants, and
lists exact replacement text. Never logs in, never edits a profile.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from .. import store
from ..config import Site, host_of, norm_url
from ..http import fetch, pmap
from ..page import parse
from ..score import key_terms
from . import Ctx, owner_dm, publish

FIELDS = ("name", "description", "category", "audience", "founder", "legal_entity", "founding_year", "hq", "logo", "url")


def _similar(a: str, b: str) -> float:
    ta, tb = set(key_terms(a)), set(key_terms(b))
    return len(ta & tb) / max(min(len(ta), len(tb)), 1)


def name_variants(texts: list[str], site: Site) -> dict[str, int]:
    """Spellings of the brand that differ from the canonical one (case/spacing), with counts."""
    canonical = site.brand_names[0]
    squashed = re.sub(r"[\s\-]", "", canonical).lower()
    pat = re.compile(r"\b" + r"[\s\-]?".join(re.escape(ch) for ch in squashed) + r"\b", re.I)
    out: dict[str, int] = {}
    for t in texts:
        for m in pat.findall(t or ""):
            if m != canonical:
                out[m] = out.get(m, 0) + 1
    return out


def surface_facts(url: str, label: str) -> dict:
    f = fetch(url, timeout=20, tries=2)
    if f.status != 200 or not f.is_html:
        return {"surface": label, "url": url, "checked": False, "status": f.status or f.error, "final": f.final_url}
    p = parse(url, f.text, f.status, f.headers)
    # The publisher entity: an Organization when there is one (an author's Person block is not the site's name)
    def types(b):
        t = b.get("@type", [])
        return t if isinstance(t, list) else [t]
    orgs = p.schema_of("Organization", "Corporation", "LocalBusiness", "NewsMediaOrganization")
    pure = [b for b in orgs if "Person" not in types(b)]
    person_publisher = next((b.get("name", "") for b in orgs if "Person" in types(b)), "")
    org = pure[0] if pure else {}
    web = (p.schema_of("WebSite") or [{}])[0]
    names = sorted({str(b["name"]) for b in pure + p.schema_of("WebSite") if b.get("name")})
    logo = org.get("logo")
    logo = logo.get("url", "") if isinstance(logo, dict) else (logo or "")
    founder = org.get("founder")
    founder = founder.get("name", "") if isinstance(founder, dict) else (founder[0].get("name", "") if isinstance(founder, list) and founder and isinstance(founder[0], dict) else str(founder or ""))
    return {"surface": label, "url": url, "checked": True, "final": f.final_url, "title": p.title, "h1": p.h1,
            "description": org.get("description") or p.meta_description or p.og_description, "og_title": p.og_title,
            "name": org.get("name") or web.get("name") or "", "names": names, "person_publisher": person_publisher,
            "logo": logo, "founder": founder,
            "founding_year": str(org.get("foundingDate", ""))[:4], "same_as": org.get("sameAs", []), "links": p.external_links}


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    canon = {k: str(v) for k, v in (site.entity or {}).items() if k in FIELDS and v}
    canon.setdefault("name", site.brand_names[0])
    canon.setdefault("url", site.home)
    surfaces = [(site.home, "homepage")]
    home = fetch(site.home, timeout=20)
    if home.status == 200:
        for m in re.finditer(r'href=["\'](https?://[^"\']+)["\']', home.text):
            u = m.group(1)
            if site.owns(u) and re.search(r"/(about|about-us|our-story|contact|team|editorial|who-we-are)/?$", urlsplit(u).path, re.I):
                surfaces.append((u, urlsplit(u).path.strip("/") or "page"))
    surfaces = list(dict.fromkeys(surfaces))[:6]
    facts = pmap(lambda s: surface_facts(*s), surfaces, workers=4)
    profiles = pmap(lambda u: surface_facts(u, f"profile {host_of(u)}"), site.public_profiles, workers=3)
    llms = fetch(site.abs("llms.txt"), tries=2)
    llms_summary = next((l[2:].strip() for l in llms.text.splitlines() if l.startswith("> ")), "") if llms.status == 200 else ""
    llms_title = next((l[2:].strip() for l in llms.text.splitlines() if l.startswith("# ")), "") if llms.status == 200 else ""

    if "description" not in canon:  # no approved positioning yet: propose one, do not invent
        home_f = facts[0] if facts else {}
        canon_note = f'no canonical description in sites.yaml; homepage says "{(home_f.get("description") or "")[:150]}"'
    else:
        canon_note = ""

    conflicts = []

    def conflict(surface, field, theirs, owner, url):
        conflicts.append({"surface": surface, "field": field, "theirs": (theirs or "")[:200], "canonical": canon.get(field, ""), "owner": owner, "url": url, "status": "open"})

    # homepage hero vs Organization schema vs canonical: disagreement is finding #1
    home_f = facts[0] if facts and facts[0].get("checked") else None
    if home_f:
        for n in home_f.get("names", []):
            if n != canon["name"]:
                conflict("homepage schema", "name", n, "Eng", site.home)
        if home_f.get("person_publisher") and home_f["person_publisher"] != canon["name"]:
            conflicts.append({"surface": "homepage schema", "field": "publisher", "theirs": f"Person+Organization \"{home_f['person_publisher']}\"",
                              "canonical": f"Organization \"{canon['name']}\" (decide which entity publishes the site)", "owner": "owner",
                              "url": site.home, "status": "open"})
    for f in facts + profiles:
        if not f.get("checked"):
            continue
        if f.get("final") and host_of(f["final"]) != host_of(f["url"]):
            conflict(f["surface"], "url", f"redirects to {f['final']}", ctx.owner, f["url"])
        desc = f.get("description") or ""
        if "description" in canon and desc and _similar(desc, canon["description"]) < 0.3:
            conflict(f["surface"], "description", desc, "Eng" if not f["surface"].startswith("profile") else ctx.owner, f["url"])
        if "category" in canon and desc and canon["category"].lower().split()[0] not in desc.lower():
            conflict(f["surface"], "category", desc[:120], "Eng" if not f["surface"].startswith("profile") else ctx.owner, f["url"])
        for field in ("founder", "founding_year", "logo"):
            if field in canon and f.get(field) and f[field] != canon[field]:
                conflict(f["surface"], field, f[field], "Eng", f["url"])
        if f["surface"].startswith("profile") and not any(site.owns(l) for l in f.get("links", [])):
            conflict(f["surface"], "url", "no link to the website", ctx.owner, f["url"])
    if llms_summary and "description" in canon and _similar(llms_summary, canon["description"]) < 0.3:
        conflict("llms.txt", "description", llms_summary, "Eng", site.abs("llms.txt"))
    audit_rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    texts = [f.get("title", "") + " " + f.get("og_title", "") + " " + f.get("name", "") for f in facts + profiles] + [llms_title] + \
            [r.get("title", "") for r in list(audit_rows.values())[:300]]
    variants = name_variants(texts, site)
    unchecked = [f for f in facts + profiles if not f.get("checked")]

    prev = store.read_json(store.data("entity", f"{site.domain}.json"), {}) or {}
    prev_keys = {(c["surface"], c["field"]) for c in prev.get("conflicts", [])}
    now_keys = {(c["surface"], c["field"]) for c in conflicts}
    checked_surfaces = {f["surface"] for f in facts + profiles if f.get("checked")}
    fixed = [k for k in prev_keys - now_keys if k[0] in checked_surfaces]  # never treat unchecked as fixed
    new = now_keys - prev_keys
    store.write_json(store.data("entity", f"{site.domain}.json"), {"updated": str(day), "surfaces": len(facts) + len(profiles) + 1,
                                                                    "conflicts": conflicts, "variants": variants, "unchecked": [f["url"] for f in unchecked],
                                                                    "canonical": canon, "note": canon_note})
    table = ["| surface | field | theirs | canonical | owner | status |", "|---|---|---|---|---|---|"]
    table += [f"| {c['surface']} | {c['field']} | {c['theirs'][:90]} | {c['canonical'][:90]} | {c['owner']} | {c['status']} |" for c in conflicts]
    allclear = [f["surface"] for f in facts + profiles if f.get("checked") and f["surface"] not in {c["surface"] for c in conflicts}]
    store.set_section(site.domain, "Entity audit", "\n".join(
        [f"_Checked {day}. Canonical: {canon}. {canon_note}_", ""] + table +
        ["", f"Brand-name variants: {variants or 'none'}", f"All clear: {', '.join(allclear) or 'none'}",
         f"Unchecked (blocked or down): {', '.join(f['url'] for f in unchecked) or 'none'}"]))

    head = f"AEO entity audit — {store.fmt_short(day)} · {len(facts) + len(profiles) + 1} surfaces · {len(conflicts)} conflicts ({len(new)} new) · {len(fixed)} fixed since last week"
    if not conflicts and not variants:
        lines = ["Do next: nothing this week.", head]
        if canon_note:
            lines.append(f"{ctx.owner}: add entity.description to sites.yaml — {canon_note}")
        return {"conflicts": 0, "post": publish(ctx, "entity", site, lines)}
    lines = ["Do next"]
    for i, c in enumerate(sorted(conflicts, key=lambda c: c["owner"] != "Eng")[:3], 1):
        if c["owner"] == "Eng":
            lines.append(f'{i}. Eng: change {c["field"]} on {c["surface"]} from "{c["theirs"][:60]}" to "{c["canonical"][:80]}" — {c["url"]}')
        else:
            lines.append(f'{i}. {ctx.owner}: edit {c["surface"]} {c["field"]} to "{c["canonical"][:80] or site.home}" — {c["url"]}')
    if variants and len(lines) < 4:
        lines.append(f'{len(lines)}. agent: write the brand as "{site.brand_names[0]}" everywhere ({sum(variants.values())} variant uses)')
    if canon_note:
        lines.append(f"{ctx.owner}: approve a canonical description in sites.yaml — {canon_note}")
    lines += [head, "Why"]
    lines += [f'• {c["surface"]} · {c["field"]} · "{c["theirs"][:70]}" vs "{c["canonical"][:70]}"' for c in conflicts[:4]]
    if variants:
        ex = list(variants)[:2]
        lines.append(f"• Bare-name variants: {sum(variants.values())} · {' · '.join(ex)}")
    lines.append(f"Details → {ctx.master_link(site, 'Entity audit')}")
    res = {"conflicts": len(conflicts), "post": publish(ctx, "entity", site, lines)}
    login = [c for c in conflicts if c["owner"] == ctx.owner and c["surface"].startswith("profile")]
    if login:
        c = login[0]
        res["dm"] = owner_dm(ctx, "entity", site, [f'{c["surface"]} · {c["field"]} is "{c["theirs"][:80]}"; needs your login or decision.',
                                                   f"Edit → {c['url']}", f'Paste: {c["canonical"] or site.home}', f"Report → reports/{day}/entity.md"])
    for c in conflicts[:3]:
        store.add_action(site.domain, f'set {c["field"]} on {c["surface"]} to "{(c["canonical"] or site.home)[:80]}"', "entity audit", c["owner"], link=c["url"], impact=15.0, when=day)
    return res
