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


def brand_key(text: str) -> str:
    """A name with case, spaces and punctuation out: "Gear Up to Fit", "GearUpToFit" and "gearuptofit" are one."""
    return re.sub(r"[^a-z0-9]+", "", str(text or "").lower())


def brand_keys(site: Site) -> set[str]:
    """Every accepted spelling of the site's name (C24.C): sites.yaml brand_names and name, and the domain form
    ("mysticaldigits.com" and "mysticaldigits"), compared case-, space- and punctuation-insensitively."""
    names = [*site.brand_names, site.name, site.domain, site.domain.rsplit(".", 1)[0]]
    return {k for k in (brand_key(n) for n in names if n) if k}


def same_brand(name: str, site: Site) -> bool:
    return brand_key(name) in brand_keys(site)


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


CANON_MISSING = "canonical facts missing (add entity: description, founder, founding_year, sameAs to sites.yaml)"
SAME_AS_CAP = 8


def same_as(home: dict) -> list[str]:
    """The site's own Organization JSON-LD sameAs (the profiles it claims), absolute http(s) URLs only."""
    v = home.get("same_as") if home.get("checked") else None
    urls = [v] if isinstance(v, str) else v if isinstance(v, list) else []
    return list(dict.fromkeys(u.strip() for u in urls if isinstance(u, str) and u.strip().startswith("http")))


def no_canon(ctx: Ctx, site: Site, facts: list[dict]) -> dict:
    """No `entity:` block in sites.yaml: there are no canonical facts to compare with, so no field is called a conflict.
    The surfaces are the site's own pages and the profiles its Organization JSON-LD lists in sameAs (what it tells
    engines about itself), recorded as observed; one owner action asks for the canonical facts. Open per-field
    entity-audit actions, which compared against defaults (the domain as the name), are closed with that reason."""
    day = ctx.day
    home = facts[0] if facts else {}
    profiles_urls = list(dict.fromkeys([*site.public_profiles, *same_as(home)]))[:SAME_AS_CAP]
    profiles = pmap(lambda u: surface_facts(u, f"profile {host_of(u)}"), profiles_urls, workers=3)
    observed = [{"surface": f["surface"], "url": f["url"], "checked": bool(f.get("checked")),
                 **({k: f.get(k) for k in ("name", "description", "founder", "founding_year", "logo")} if f.get("checked") else
                    {"status": f.get("status")})} for f in facts + profiles]
    links_back = [f["url"] for f in profiles if f.get("checked") and any(site.owns(l) for l in f.get("links", []))]
    unchecked = [f["url"] for f in facts + profiles if not f.get("checked")]
    store.write_json(store.data("entity", f"{site.domain}.json"), {
        "updated": str(day), "surfaces": len(facts) + len(profiles), "conflicts": [], "variants": {},
        "unchecked": unchecked, "canonical": {},
        "canonical_missing": True, "same_as": profiles_urls, "observed": observed, "profiles_linking_back": links_back,
        "note": "no entity block in sites.yaml: nothing is compared until the canonical facts are set"})
    rows = store.actions()
    closed = 0
    for r in rows:
        if (r.get("site") == site.domain and r.get("source") == "entity audit" and r.get("status") != "done"
                and str(r.get("action", "")).startswith("set ")):
            r["status"], r["done"] = "done", str(day)
            r["evidence"] = (str(r.get("evidence") or "") + f" · closed {day}: compared with defaults, not canonical facts "
                             "(no entity block in sites.yaml)").strip(" ·")
            closed += 1
    if closed:
        store.save_actions(rows)
    _, created = store.add_action(site.domain, CANON_MISSING, "entity audit", ctx.owner, link=site.home,
                                  evidence=f"homepage Organization sameAs lists {len(profiles_urls)} profile(s)"
                                           + (f"; {len(links_back)} link back to the site" if profiles else ""),
                                  impact=15.0, when=day, key=f"entity canonical missing {site.domain}")
    store.set_section(site.domain, "Entity audit", "\n".join(
        [f"_Checked {day}. No entity block in sites.yaml: nothing compared._", "",
         f"Surfaces: {', '.join(f['url'] for f in facts + profiles) or 'none'}",
         f"Organization sameAs: {', '.join(profiles_urls) or 'none'}"]))
    lines = ["Do next", f"1. {ctx.owner}: {CANON_MISSING}",
             f"AEO entity audit — {store.fmt_short(day)} · {len(facts) + len(profiles)} surfaces read, nothing compared "
             f"(no canonical facts) · {len(profiles_urls)} sameAs profiles" + (f" · {closed} default-based actions closed" if closed else ""),
             f"Details → {ctx.master_link(site, 'Entity audit')}"]
    if not (created or closed):       # the same ask as last week: logged, not posted again
        store.log_run("entity", site.domain, f"{CANON_MISSING}: still open", day)
        return {"conflicts": 0, "canonical_missing": True, "closed": 0, "action_new": False, "unchecked": len(unchecked),
                **current_keys(site, [CANON_MISSING], unchecked, key=f"entity canonical missing {site.domain}")}
    return {"conflicts": 0, "canonical_missing": True, "closed": closed, "action_new": created, "unchecked": len(unchecked),
            **current_keys(site, [CANON_MISSING], unchecked, key=f"entity canonical missing {site.domain}"),
            "post": publish(ctx, "entity", site, lines)}


def current_keys(site: Site, actions: list[str], unchecked: list, key: str | None = None) -> dict:
    """C6 (v14, C24.C): the keys of every ask this run still has, so store.sweep closes the rest, per surface: an open
    row about a surface this run could not read (a profile that blocks bots, a page that did not answer; `unchecked`:
    fact dicts with "surface" and "url", or URLs) is carried as current, since its conflict may still be there. So a
    site whose social profiles block the runner still has its readable surfaces swept."""
    keys = [k for a in actions for k in store.action_keys(a, key if len(actions) == 1 else None)]
    urls = {norm_url(str(u.get("url") if isinstance(u, dict) else u)) for u in unchecked}
    labels = {str(u.get("surface")) for u in unchecked if isinstance(u, dict) and u.get("surface")}
    for r in store.open_actions(site.domain):
        if r.get("source") != "entity audit":
            continue
        text = str(r.get("action") or "")
        if norm_url(str(r.get("link") or "")) in urls or any(f" on {lb} to " in text for lb in labels):
            keys += [k for k in (r.get("key"), *store.action_keys(text)) if k]
    return {"current_keys": {"entity audit": sorted(set(keys))}}


def action_text(c: dict, site: Site) -> str:
    return f'set {c["field"]} on {c["surface"]} to "{(c["canonical"] or site.home)[:80]}"'


def canonical(site: Site) -> dict:
    """The canonical facts the audit compares with: sites.yaml `entity:` (FIELDS only), the name and url defaulting to
    the first brand name and the home page. {} when the site has no entity block (nothing is canonical then). The
    AI-answer accuracy check (answer_intel) reads the same record."""
    if not site.entity:
        return {}
    canon = {k: str(v) for k, v in (site.entity or {}).items() if k in FIELDS and v}
    canon.setdefault("name", site.brand_names[0])
    canon.setdefault("url", site.home)
    return canon


def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    canon = canonical(site) or {"name": site.brand_names[0], "url": site.home}
    surfaces = [(site.home, "homepage")]
    home = fetch(site.home, timeout=20)
    if home.status == 200:
        for m in re.finditer(r'href=["\'](https?://[^"\']+)["\']', home.text):
            u = m.group(1)
            if site.owns(u) and re.search(r"/(about|about-us|our-story|contact|team|editorial|who-we-are)/?$", urlsplit(u).path, re.I):
                surfaces.append((u, urlsplit(u).path.strip("/") or "page"))
    surfaces = list(dict.fromkeys(surfaces))[:6]
    facts = pmap(lambda s: surface_facts(*s), surfaces, workers=4)
    if not site.entity:
        return no_canon(ctx, site, facts)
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
            if not same_brand(n, site) and brand_key(n) != brand_key(canon["name"]):   # a spelling of the brand is no conflict
                conflict("homepage schema", "name", n, "Eng", site.home)
        if home_f.get("person_publisher") and not same_brand(home_f["person_publisher"], site):
            # a person publishing their own site is a valid choice: observed and reported, never an ask (C24.C)
            conflicts.append({"surface": "homepage schema", "field": "publisher", "theirs": f"Person+Organization \"{home_f['person_publisher']}\"",
                              "canonical": f"Organization \"{canon['name']}\" (a Person publisher is valid; watched, not asked)",
                              "owner": "info", "url": site.home, "status": "info"})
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
    asks = [c for c in conflicts if c["owner"] != "info"]
    if not asks and not variants:
        lines = ["Do next: nothing this week.", head]
        if canon_note:
            lines.append(f"{ctx.owner}: add entity.description to sites.yaml — {canon_note}")
        return {"conflicts": 0, "unchecked": len(unchecked), **current_keys(site, [], unchecked),
                "post": publish(ctx, "entity", site, lines)}
    lines = ["Do next"]
    for i, c in enumerate(sorted(asks, key=lambda c: c["owner"] != "Eng")[:3], 1):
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
    # `unchecked`: surfaces blocked or down this run; the owner queue's expiry counts only runs that read all (C17.C)
    res = {"conflicts": len(conflicts), "unchecked": len(unchecked), "post": publish(ctx, "entity", site, lines)}
    login = [c for c in conflicts if c["owner"] == ctx.owner and c["surface"].startswith("profile")]
    if login:
        c = login[0]
        res["dm"] = owner_dm(ctx, "entity", site, [f'{c["surface"]} · {c["field"]} is "{c["theirs"][:80]}"; needs your login or decision.',
                                                   f"Edit → {c['url']}", f'Paste: {c["canonical"] or site.home}', f"Report → reports/{day}/entity.md"])
    for c in asks[:3]:
        store.add_action(site.domain, action_text(c, site), "entity audit", c["owner"], link=c["url"], impact=15.0, when=day)
    # every ask found (also past the three raised) is current: the sweep closes only what the run no longer finds
    res.update(current_keys(site, [action_text(c, site) for c in asks], unchecked))
    return res
