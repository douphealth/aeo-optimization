"""The autonomous fixer: applies AEO fixes to WordPress posts, opt-in per site.

Fixes (enable by name under `auto_fix` in sites.yaml, globally or per site):
  faq_schema   pages that show 2+ question/answer pairs but carry no FAQPage markup get FAQPage
               JSON-LD built only from their own visible Q&A (no new content).
  answer_box   pages whose first 70 words do not answer their question get a 40-70 word
               "Quick answer" paragraph at the top, drafted by Claude from the page's own text.
               Every number in it must appear in the page (otherwise it is not applied).
  internal_links  one contextual link to a page that needs it (not indexed, page-1 push, orphan; see
               links.py) from an indexed page on the same topic, on a phrase that already sits in one of
               the source's paragraphs. No new copy; at most 3 engine links per post, 10 per site per run,
               one per source per run, and two per target in total.

Safety: dry run unless --apply; only sites whose WP_AUTH_<DOMAIN> secret is set; a copy of the old
content goes to backups/<domain>/<post id>-<date>.html and WordPress keeps a revision; markers make
every fix idempotent; the live page is re-fetched after each save and the result is logged.
"""
from __future__ import annotations

import csv
import json
import re
import time
from collections import Counter

from .. import store
from ..config import Site, norm_url
from ..http import fetch_as
from ..page import parse
from ..wp import NoAccess, WordPress, auth_for
from . import Ctx
from .answerability import draft_for, numbers_grounded
from .generate import faq_jsonld

FAQ_MARK = "aeo-faq"
ANSWER_MARK = "aeo-quick-answer"
LINK_MARK = "aeo-link"
MAX_ENGINE_LINKS_PER_POST = 3
MAX_LINKS_PER_RUN = 10
TAG = re.compile(r"(<[^>]+>)")
HREF = re.compile(r"""href\s*=\s*["']([^"']+)["']""", re.I)


def insert_link(raw: str, target_url: str, anchors: list[str]) -> tuple[str, str] | None:
    """Link the first natural occurrence of an anchor phrase inside a paragraph's own text.

    Never inside an existing link, a heading, the quick-answer box or an attribute; never when the post
    already links to the target or already carries MAX_ENGINE_LINKS_PER_POST engine links.
    Returns (new_raw, anchor_text) or None.
    """
    target = norm_url(target_url)
    if any(norm_url(h) == target for h in HREF.findall(raw) if h.startswith("http")):
        return None
    if raw.count(f'class="{LINK_MARK}"') >= MAX_ENGINE_LINKS_PER_POST:
        return None
    href = target_url.replace('"', "%22")
    for anchor in anchors:
        words = anchor.split()
        if not words:
            continue
        pat = re.compile(r"(?<![\w-])(" + r"\s+".join(re.escape(w) for w in words) + r")(?![\w-])", re.I)
        for pm in re.finditer(r"<p\b([^>]*)>(.*?)</p>", raw, re.S | re.I):
            if ANSWER_MARK in pm.group(1):
                continue
            parts = TAG.split(pm.group(2))
            depth = 0
            for i, part in enumerate(parts):
                if part.startswith("<"):
                    low = part.lower()
                    if re.match(r"<(a|code|button)\b", low):
                        depth += 1
                    elif re.match(r"</(a|code|button)\s*>", low):
                        depth = max(0, depth - 1)
                    continue
                if depth:
                    continue
                m = pat.search(part)
                if m:
                    parts[i] = part[:m.start()] + f'<a class="{LINK_MARK}" href="{href}">{m.group(1)}</a>' + part[m.end():]
                    s, e = pm.span(2)
                    return raw[:s] + "".join(parts) + raw[e:], m.group(1)
    return None


def faq_block(url: str, pairs: list[dict], gutenberg: bool) -> str:
    payload = json.dumps(faq_jsonld(url, pairs), ensure_ascii=False).replace("</", "<\\/")
    script = f'<script type="application/ld+json">{payload}</script>'
    return f"\n\n<!-- wp:html -->\n{script}\n<!-- /wp:html -->\n" if gutenberg else f"\n\n{script}\n"


def answer_block(text: str, gutenberg: bool) -> str:
    safe = text.replace("<", "&lt;").replace(">", "&gt;")
    p = f'<p class="{ANSWER_MARK}"><strong>Quick answer:</strong> {safe}</p>'
    return f'<!-- wp:paragraph {{"className":"{ANSWER_MARK}"}} -->\n{p}\n<!-- /wp:paragraph -->\n\n' if gutenberg else f"{p}\n\n"


def plan(ctx: Ctx, site: Site, allowed: list[str]) -> list[dict]:
    rows = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
    done = {(f["url"], f["fix"]) for f in store.read_json(store.data("fixes", f"{site.domain}.json"), []) or [] if f.get("result") in ("live", "saved")}
    out = []
    for r in sorted(rows.values(), key=lambda r: -(r.get("demand") or 0)):
        for issue in r.get("issues", []):
            fix = issue.get("auto")
            if fix in allowed and (r["url"], fix) not in done and fix in ("faq_schema", "answer_box"):
                out.append({"url": r["url"], "fix": fix, "row": r})
    out = out[: site.max_fixes_per_run]
    if "internal_links" in allowed:
        linked = Counter(f.get("target") for f in store.read_json(store.data("fixes", f"{site.domain}.json"), []) or []
                         if f.get("fix") == "internal_links" and f.get("result") in ("live", "saved"))
        jobs = [{"url": s["target"], "fix": "internal_links", "row": {}, "target": s["target"], "anchors": s.get("anchors", []),
                 "sources": [c["url"] for c in s.get("sources", [])]}
                for s in (store.read_json(store.data("links", f"{site.domain}.json"), {}) or {}).get("suggestions", [])
                if linked[s["target"]] < 2 and s.get("anchors")]
        out += jobs[:MAX_LINKS_PER_RUN]
    return out


def link_one(ctx: Ctx, site: Site, wp: WordPress, job: dict, apply: bool, touched: set[str]) -> dict:
    """internal_links: add one contextual link to the target from the first source where an anchor already reads naturally."""
    target = job["target"]
    rec = {"date": str(ctx.day), "url": "", "target": target, "fix": "internal_links", "result": "skipped",
           "detail": "no source paragraph contains an anchor phrase"}
    for src in job["sources"]:
        if norm_url(src) in touched:
            continue
        post = wp.find(src)
        if not post:
            continue
        hit = insert_link(post["raw"], target, job["anchors"])
        if not hit:
            continue
        new, anchor = hit
        rec.update(url=src, anchor=anchor)
        if not apply:
            rec.update(result="planned", detail=f'would link "{anchor}" → {target} in post {post["id"]}')
            return rec
        backup = store.path("backups", site.domain, f"{post['id']}-{ctx.day}.html")
        if not backup.exists():
            store.write_text(backup, post["raw"])
        wp.save(post["kind"], post["id"], new)
        touched.add(norm_url(src))
        rec["post_id"] = post["id"]
        time.sleep(3)
        live = fetch_as(src, "Googlebot")
        ok = live.status == 200 and norm_url(target) in {norm_url(u) for u in parse(src, live.text).internal_links}
        rec.update(result="live" if ok else "saved", detail=f'"{anchor}" → {target}' + ("" if ok else " (not visible yet)"))
        return rec
    return rec


def apply_one(ctx: Ctx, site: Site, wp: WordPress, job: dict, apply: bool) -> dict:
    url, fix, row = job["url"], job["fix"], job["row"]
    rec = {"date": str(ctx.day), "url": url, "fix": fix, "result": "", "detail": ""}
    post = wp.find(url)
    if not post:
        rec.update(result="skipped", detail="no published post/page with this URL")
        return rec
    raw = post["raw"]
    gutenberg = "<!-- wp:" in raw
    if fix == "faq_schema":
        if "FAQPage" in raw or FAQ_MARK in raw:
            rec.update(result="skipped", detail="FAQPage already in the post")
            return rec
        pairs = row.get("faq_pairs") or []
        if len(pairs) < 2:
            rec.update(result="skipped", detail="fewer than 2 visible Q&A pairs")
            return rec
        new = raw.rstrip() + faq_block(url, pairs, gutenberg)
    else:
        if ANSWER_MARK in raw or re.search(r"quick answer|short answer|tl;dr|in short:", raw[:3000], re.I):
            rec.update(result="skipped", detail="the post already opens with a short answer")
            return rec
        drafts = (store.read_json(store.data("answerability", f"{site.domain}.json"), {}) or {}).get("drafts", {})
        intro = (drafts.get(norm_url(url)) or {}).get("intro")
        f = fetch_as(url, "Googlebot")
        page_text = parse(url, f.text).main_text if f.status == 200 else ""
        if not intro and page_text:
            d = draft_for(ctx, site, url, row.get("question") or row.get("title", ""), page_text)
            intro = (d or {}).get("intro")
        if not intro:
            rec.update(result="skipped", detail="no grounded draft (Claude key missing or draft rejected)")
            return rec
        words = len(intro.split())
        if not (25 <= words <= 90) or not numbers_grounded(intro, page_text or raw):
            rec.update(result="skipped", detail=f"draft failed checks ({words} words or unsupported numbers)")
            return rec
        new = answer_block(intro, gutenberg) + raw.lstrip()
        rec["text"] = intro
    if not apply:
        rec.update(result="planned", detail=f"would save post {post['id']}")
        return rec
    backup = store.path("backups", site.domain, f"{post['id']}-{ctx.day}.html")
    if not backup.exists():
        store.write_text(backup, raw)
    wp.save(post["kind"], post["id"], new)
    rec["post_id"] = post["id"]
    time.sleep(3)
    live = fetch_as(url, "Googlebot")
    ok = live.status == 200 and ((fix == "faq_schema" and "FAQPage" in live.text) or (fix == "answer_box" and ANSWER_MARK in live.text))
    rec.update(result="live" if ok else "saved", detail="confirmed on the live page" if ok else "saved; not visible yet (cache?)")
    return rec


def run(ctx: Ctx, site: Site, apply: bool = False) -> dict:
    allowed = ctx.cfg.fixes_for(site)
    if not allowed or not site.wordpress:
        return {"planned": 0, "reason": "no auto_fix enabled" if site.wordpress else "not WordPress"}
    if apply and not auth_for(site.domain):
        return {"planned": 0, "reason": f"no WP_AUTH_{re.sub(r'[^A-Za-z0-9]', '_', site.domain).upper()} secret"}
    jobs = plan(ctx, site, allowed)
    wp = WordPress(site.domain)
    log = []
    touched: set[str] = set()
    for job in jobs:
        try:
            rec = link_one(ctx, site, wp, job, apply, touched) if job["fix"] == "internal_links" else apply_one(ctx, site, wp, job, apply)
        except NoAccess as exc:
            log.append({"date": str(ctx.day), "url": job["url"], "fix": job["fix"], "result": "no access", "detail": str(exc)})
            break
        except Exception as exc:  # one post failing must not stop the rest
            rec = {"date": str(ctx.day), "url": job["url"], "fix": job["fix"], "result": "error", "detail": f"{type(exc).__name__}: {str(exc)[:200]}"}
        log.append(rec)
        ctx.log(f"[{site.domain}] {rec['fix']:<11} {rec['result']:<8} {rec['url']} {rec.get('detail', '')}")
        if apply and rec["result"] in ("live", "saved"):
            time.sleep(site.fix_pause)
    if apply:
        history = store.read_json(store.data("fixes", f"{site.domain}.json"), []) or []
        store.write_json(store.data("fixes", f"{site.domain}.json"), history + [r for r in log if r["result"] not in ("planned",)])
    path = store.path("reports", str(ctx.day), "fix-log.csv")
    path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["date", "site", "url", "fix", "result", "detail"], extrasaction="ignore")
        if new_file:
            w.writeheader()
        for r in log:
            w.writerow({**r, "site": site.domain})
    return {"planned": len(jobs), "applied": sum(1 for r in log if r["result"] in ("live", "saved")), "log": log}
