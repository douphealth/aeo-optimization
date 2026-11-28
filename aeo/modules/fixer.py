"""The autonomous fixer: applies AEO fixes to WordPress posts, opt-in per site.

Fixes (enable by name under `auto_fix` in sites.yaml, globally or per site):
  faq_schema   pages that show 2+ question/answer pairs but carry no FAQPage markup get FAQPage
               JSON-LD built only from their own visible Q&A (no new content).
  answer_box   pages whose first 70 words do not answer their question get a 40-70 word
               "Quick answer" paragraph at the top, drafted by Claude from the page's own text.
               Every number in it must appear in the page (otherwise it is not applied).

Safety: dry run unless --apply; only sites whose WP_AUTH_<DOMAIN> secret is set; a copy of the old
content goes to backups/<domain>/<post id>-<date>.html and WordPress keeps a revision; markers make
every fix idempotent; the live page is re-fetched after each save and the result is logged.
"""
from __future__ import annotations

import csv
import json
import re
import time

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
    return out[: site.max_fixes_per_run]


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
    for job in jobs:
        try:
            rec = apply_one(ctx, site, wp, job, apply)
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
