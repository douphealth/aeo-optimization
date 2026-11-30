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
import hashlib
import html
import json
import re
import subprocess
import sys
import time
from collections import Counter
from datetime import timedelta
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from .. import store
from ..config import Site, norm_url
from ..http import fetch_as
from ..page import parse
from ..wp import NoAccess, WordPress, auth_for
from . import Ctx
from .answerability import draft_for, numbers_grounded
from .generate import faq_jsonld
from .indexation import is_utility

FAQ_MARK = "aeo-faq"
ANSWER_MARK = "aeo-quick-answer"
LINK_MARK = "aeo-link"
MAX_ENGINE_LINKS_PER_POST = 3
MAX_LINKS_PER_RUN = 10
RETRY_SKIPPED_AFTER_DAYS = 7
# never link inside these: comments (Gutenberg block comments too), raw-text and embedded elements
OPAQUE = re.compile(r"<!--.*?-->|<(script|style|textarea|template|code|pre|svg|noscript|iframe|object|math)\b.*?</\1\s*>", re.S | re.I)
# a start tag whose quoted attribute values may contain "<p>" or ">" (both are legal there)
START_TAG = re.compile(r"""<[A-Za-z][^\s/>]*+(?:\s*+(?:/|[^\s/>][^\s/>=]*+(?:\s*+=\s*+(?:"[^"]*+"|'[^']*+'|[^\s>]++))?+))*+\s*+>""")
# Gutenberg block delimiters; only core paragraph blocks (or classic content) are edited
BLOCK = re.compile(r"<!--\s+(/?)wp:([a-z0-9][a-z0-9/_-]*)\b.*?(/?)-->", re.S)
QUOTED = re.compile(r"""("[^"]*"|'[^']*')""")
SHORTCODE = re.compile(r"\[/?[A-Za-z][\w-]*(?:[\s/=][^\]]*)?\]")
# the text goes on with a numeral or model code: the phrase is part of a longer name ("World War" in "World War I")
CODE_AFTER = re.compile(r"\s+(?:[IVXLCivxlc]{1,4}|\d+[A-Za-z]{0,2}|[A-Za-z]\d[A-Za-z\d]*)(?![\w-])")
HREF = re.compile(r"""\bhref\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>"']+))""", re.I)
TAG = re.compile(r"<[^>]*>")
# elements a paragraph or phrase must not sit inside when it is linked
BLOCKERS = ("a", "button", "label", "summary", "figcaption", "select", "h1", "h2", "h3", "h4", "h5", "h6")


def _blank(m: re.Match) -> str:
    return re.sub(r"[^\n]", " ", m.group(0))


def mask(raw: str) -> str:
    """Same length as raw, with comments, raw-text elements and quoted attribute values blanked, so a
    search on it only sees real markup and visible text, and its positions map 1:1 onto raw."""
    m = OPAQUE.sub(_blank, raw)
    return START_TAG.sub(lambda t: QUOTED.sub(lambda q: q.group(0)[0] + " " * (len(q.group(0)) - 2) + q.group(0)[-1], t.group(0)), m)


def _inside(masked: str, pos: int) -> bool:
    before = masked[:pos]
    for t in BLOCKERS:
        if len(re.findall(rf"<{t}\b", before, re.I)) > len(re.findall(rf"</{t}\s*>", before, re.I)):
            return True
    return False


def block_at(raw: str, pos: int) -> str | None:
    """The innermost Gutenberg block open at `pos`, or None for classic content."""
    stack: list[str] = []
    for m in BLOCK.finditer(raw, 0, pos):
        closing, name, selfclose = m.groups()
        if selfclose:
            continue
        if closing:
            if name in stack:
                while stack and stack.pop() != name:
                    pass
        else:
            stack.append(name)
    return stack[-1] if stack else None


def engine_links(raw: str) -> int:
    return raw.count(f'class="{LINK_MARK}"')


def links_to(raw: str, target_url: str, base: str = "") -> bool:
    target = norm_url(target_url)
    for groups in HREF.findall(raw):
        h = html.unescape(next((g for g in groups if g), "")).strip()
        if not h or h.startswith(("#", "mailto:", "tel:", "javascript:")):
            continue
        if norm_url(urljoin(base or target_url, h)) == target:
            return True
    return False


def insert_link(raw: str, target_url: str, anchors: list[str], base: str = "") -> tuple[str, str] | None:
    """Link the first natural occurrence of an anchor phrase in a paragraph's visible text.

    Never inside an existing link, a heading, a button or label, the quick-answer box, a comment, a script,
    style or code block, an attribute value, a paragraph with a shortcode, or any Gutenberg block other than a
    core paragraph or the Classic block (a plugin block's HTML must keep matching its saved attributes). Never when the post already
    links to the target (absolute, relative or unquoted href) or carries MAX_ENGINE_LINKS_PER_POST engine
    links. Returns (new_raw, anchor_text) or None.
    """
    if links_to(raw, target_url, base) or engine_links(raw) >= MAX_ENGINE_LINKS_PER_POST:
        return None
    masked = mask(raw)
    href = html.escape(target_url, quote=True)
    for anchor in anchors:
        words = anchor.split()
        if not words:
            continue
        pat = re.compile(r"(?<![\w-])(" + r"\s+".join(re.escape(w) for w in words) + r")(?![\w-])", re.I)
        for pm in re.finditer(r"<p\b([^>]*)>(.*?)</p\s*>", masked, re.S | re.I):
            s, e = pm.span(2)
            if ANSWER_MARK in raw[pm.start(1):pm.end(1)] or SHORTCODE.search(raw[s:e]):
                continue
            if block_at(raw, pm.start()) not in (None, "paragraph"):   # None: classic content or a top-level Classic block
                continue
            depth, pos = 0, s
            for tm in list(TAG.finditer(masked, s, e)) + [None]:
                end = tm.start() if tm else e
                m = pat.search(masked, pos, end) if not depth else None
                if m and CODE_AFTER.match(masked, m.end(), end):
                    m = None
                if m and raw[m.start():m.end()] == masked[m.start():m.end()] and not _inside(masked, m.start()):
                    text = raw[m.start():m.end()]
                    return raw[:m.start()] + f'<a class="{LINK_MARK}" href="{href}">{text}</a>' + raw[m.end():], text
                if tm is None:
                    break
                low = tm.group(0).lower()
                if re.match(r"<(a|button|label)\b", low):
                    depth += 1
                elif re.match(r"</(a|button|label)\s*>", low):
                    depth = max(0, depth - 1)
                pos = tm.end()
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
        history = [f for f in store.read_json(store.data("fixes", f"{site.domain}.json"), []) or [] if f.get("fix") == "internal_links"]
        linked = Counter(f.get("target") for f in history if f.get("result") in ("live", "saved", "unconfirmed"))
        # a target that found no usable source recently waits, so it does not hold a slot every run
        recent = str(ctx.day - timedelta(days=RETRY_SKIPPED_AFTER_DAYS))
        # only the same wording waits: a new plan with other anchors is tried at once
        waiting = {(f.get("target"), f.get("anchors_sig")) for f in history
                   if f.get("result") in ("skipped", "error") and f.get("date", "") > recent}
        jobs = [{"url": s["target"], "fix": "internal_links", "row": {}, "target": s["target"], "anchors": s.get("anchors", []),
                 "sources": [c["url"] for c in s.get("sources", [])]}
                for s in (store.read_json(store.data("links", f"{site.domain}.json"), {}) or {}).get("suggestions", [])
                if linked[s["target"]] < 2 and s.get("anchors") and (s["target"], anchors_sig(s["anchors"])) not in waiting]
        out += jobs[:MAX_LINKS_PER_RUN]
    return out


def anchors_sig(anchors: list[str]) -> str:
    return hashlib.sha1("|".join(anchors).encode("utf-8")).hexdigest()[:10]


def flat_text(raw: str) -> str:
    """Lower-case visible text of a post, for a cheap does-it-contain-the-phrase check before insert_link."""
    return " ".join(html.unescape(TAG.sub(" ", OPAQUE.sub(" ", raw))).lower().split())


# pages about the site itself: a contextual link to an article does not belong there
NOT_A_LINK_SOURCE = re.compile(r"/(about(-us)?|about-[a-z-]+|editorial[a-z-]*|fact-check[a-z-]*|corrections?|our-team|team|"
                               r"meet-[a-z-]+|start-here|advertise[a-z-]*|write-for-us|work-with-us|newsletter|subscribe|"
                               r"how-we-[a-z-]+|methodology|disclaimer[a-z-]*)(/|$)", re.I)


def site_posts(wp: WordPress) -> dict[str, dict]:
    """norm url -> {post, flat} for every published post and page a link may go into: not the homepage, utility
    pages (contact, privacy) or pages about the site itself (about, editorial policy, start here)."""
    out = {}
    for post in wp.all_posts():
        path = urlsplit(post["link"]).path
        if path.strip("/") and not is_utility(post["link"]) and not NOT_A_LINK_SOURCE.search(path):
            out[norm_url(post["link"])] = {"post": post, "flat": flat_text(post["raw"])}
    return out


def link_one(ctx: Ctx, site: Site, wp: WordPress, job: dict, apply: bool, touched: set[str],
             corpus: dict[str, dict] | None = None, rank=None) -> dict:
    """internal_links: add one contextual link to the target from a post where an anchor already reads naturally.

    With `corpus` (every published post, read once per run) any post on the site can carry the link: the
    planner's sources are tried first, then the rest by search demand (`rank`), and only posts whose visible
    text holds an anchor phrase are looked at closely. Without it, only the planner's sources are tried."""
    target = job["target"]
    tk = norm_url(target)
    rec = {"date": str(ctx.day), "url": "", "target": target, "fix": "internal_links", "result": "skipped", "detail": "",
           "anchors_sig": anchors_sig(job["anchors"])}
    phrases = [" ".join(a.lower().split()) for a in job["anchors"] if a.strip()]
    hinted = [norm_url(u) for u in job["sources"]]
    if corpus is None:
        order = list(dict.fromkeys(hinted))
        urls = {norm_url(u): u for u in job["sources"]}
    else:
        hint_set = set(hinted)
        rest = sorted((k for k in corpus if k not in hint_set), key=lambda k: -(rank(k) if rank else 0.0))
        order = list(dict.fromkeys(hinted + rest))
        urls = {**{norm_url(u): u for u in job["sources"]}, **{k: corpus[k]["post"]["link"] for k in corpus}}
    why, busy, looked = [], False, 0
    for key in order:
        if key == tk:
            continue
        hint = key in hinted
        src = urls.get(key, key)
        post = None
        if corpus is not None:
            entry = corpus.get(key)
            if entry is None:
                if hint:
                    why.append(f"{urlsplit(src).path}: not a published post or page")
                continue
            if not any(ph in entry["flat"] for ph in phrases):
                if hint:
                    why.append(f"{urlsplit(src).path}: no anchor phrase in its text")
                continue
            post = entry["post"]
        if key in touched:
            busy = True
            why.append(f"{urlsplit(src).path}: already edited this run")
            continue
        if post is None:
            post = wp.find(src)
            if not post:
                why.append(f"{urlsplit(src).path}: no WordPress post or page at this URL")
                continue
        looked += 1
        if links_to(post["raw"], target, src):
            if hint or corpus is None:
                why.append(f"{urlsplit(src).path}: already links to it")
            continue
        if engine_links(post["raw"]) >= MAX_ENGINE_LINKS_PER_POST:
            if hint or corpus is None:
                why.append(f"{urlsplit(src).path}: already has {MAX_ENGINE_LINKS_PER_POST} engine links")
            continue
        hit = insert_link(post["raw"], target, job["anchors"], base=src)
        if not hit:
            if hint or corpus is None:
                why.append(f"{urlsplit(src).path}: no paragraph with an anchor phrase")
            continue
        new, anchor = hit
        rec.update(url=src, anchor=anchor)
        touched.add(key)          # dry runs choose sources exactly as --apply would
        if not apply:
            rec.update(result="planned", detail=f'would link "{anchor}" → {target} in post {post["id"]}')
            return rec
        backup = store.path("backups", site.domain, f"{post['id']}-{ctx.day}.html")
        if not backup.exists():
            store.write_text(backup, post["raw"])
        rec["post_id"] = post["id"]
        try:
            wp.save(post["kind"], post["id"], new)
        except NoAccess:
            raise
        except Exception as exc:
            # a save can commit and still fail (timeout, a hook's 500): look before calling it an error
            try:
                after = wp.find(src)
            except Exception as exc2:   # cannot tell whether the write landed: count it, so the cap holds
                rec.update(result="unconfirmed", detail=f"save raised {type(exc).__name__}; re-read raised {type(exc2).__name__}")
                return rec
            if not (after and links_to(after["raw"], target, src)):
                rec.update(result="error", detail=f"save failed: {type(exc).__name__}: {str(exc)[:160]}")
                return rec
        if corpus is not None and key in corpus:
            corpus[key] = {"post": {**post, "raw": new}, "flat": flat_text(new)}
        time.sleep(3)
        live = fetch_as(src, "Googlebot")
        ok = live.status == 200 and norm_url(target) in {norm_url(u) for u in parse(src, live.text).internal_links}
        rec.update(result="live" if ok else "saved", detail=f'"{anchor}" → {target}' + ("" if ok else " (not visible yet)"))
        return rec
    if corpus is not None:
        why.insert(0, f"no published post has an anchor phrase in a linkable paragraph "
                      f"({len(corpus)} posts searched, {looked} read closely)")
    rec["detail"] = "; ".join(why) or "no sources"
    if busy:
        rec["result"] = "deferred"   # a source was busy, not unusable: try again next run, do not park the target
    return rec


HIDDEN_FAQ = "FAQPage is in the post but not on the live page (something strips it when the page is shown); not changed"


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
            live = fetch_as(url, "Googlebot")
            if live.status == 200 and "FAQPage" not in live.text:
                # never a second copy: once the filter is found, the first one would show up too
                rec.update(result="skipped", detail=HIDDEN_FAQ)
            else:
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


VALIDATOR = Path(__file__).resolve().parents[1] / "vendor" / "portfolio_growth" / "validate_action_plan.py"
PLAN_TYPES = {"faq_schema": "schema-change", "answer_box": "content-edit", "internal_links": "internal-link"}
PLAN_TEXT = {
    "faq_schema": ("the page shows 2+ Q&A pairs and has no FAQPage markup (engine audit)",
                   "re-fetch the live page as Googlebot and find FAQPage JSON-LD"),
    "answer_box": ("the page's question has no direct answer in its opening; draft grounded in the page text",
                   "re-fetch the live page as Googlebot and find the answer block"),
    "internal_links": ("the target needs crawl or ranking help and the source is an indexed page on the same topic (links plan)",
                       "re-fetch the live source page as Googlebot and find the link to the target"),
}


def action_plan(ctx: Ctx, site: Site, jobs: list[dict]) -> list[dict]:
    """The run's writes in the portfolio-growth-command-center action-plan format."""
    out = []
    for j in jobs:
        evidence, validation = PLAN_TEXT.get(j["fix"], ("", ""))
        written = ((" | ".join(j.get("sources") or []) or f"any published post on {site.domain} whose paragraph holds an anchor phrase")
                   if j["fix"] == "internal_links" else j["url"])
        out.append({"title": f"{j['fix']} on {j['url']}", "target": written or j["url"], "link_target": j["url"] if j["fix"] == "internal_links" else "",
                    "action_type": PLAN_TYPES.get(j["fix"], j["fix"]),
                    "evidence": evidence, "validation": validation, "permission_level": "P3", "risk": "low",
                    "backup": f"backups/{site.domain}/<post id>-{ctx.day}.html before the save; WordPress keeps a revision",
                    "rollback": "restore the backup's content to the post (or its previous WordPress revision)",
                    "success_metric": "page clicks and impressions against the rest of the site (impact module)",
                    "observation_window": "28 days"})
    return out


def validate_plan(actions: list[dict]) -> dict:
    """Run the skill's validator; anything but a clean answer blocks the writes (fail closed)."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "plan.json"
        f.write_text(json.dumps({"actions": actions}), encoding="utf-8")
        try:
            r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(VALIDATOR), str(f), "--json"],
                               capture_output=True, text=True, encoding="utf-8", timeout=120)
            res = json.loads(r.stdout)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            return {"status": "blocked", "errors": [f"validator did not run: {type(exc).__name__}"], "warnings": []}
    return res


def run(ctx: Ctx, site: Site, apply: bool = False) -> dict:
    allowed = ctx.cfg.fixes_for(site)
    if not allowed or not site.wordpress:
        return {"planned": 0, "reason": "no auto_fix enabled" if site.wordpress else "not WordPress"}
    if apply and not auth_for(site.domain):
        return {"planned": 0, "reason": f"no WP_AUTH_{re.sub(r'[^A-Za-z0-9]', '_', site.domain).upper()} secret"}
    jobs = plan(ctx, site, allowed)
    if apply and jobs:
        actions = action_plan(ctx, site, jobs)
        check = validate_plan(actions)
        store.write_json(store.data("fixes", "plans", f"{site.domain}-{ctx.day}.json"), {"actions": actions, "validation": check})
        if check.get("status") == "blocked":
            ctx.log(f"[{site.domain}] fixer blocked by the action-plan check: {'; '.join(check.get('errors', []))[:300]}")
            store.log_run("fix", site.domain, "blocked by the action-plan safety check", ctx.day)
            return {"planned": len(jobs), "applied": 0, "reason": "blocked by the action-plan safety check"}
    wp = WordPress(site.domain)
    log = []
    touched: set[str] = set()
    corpus = rank = None
    if any(j["fix"] == "internal_links" for j in jobs):
        try:
            corpus = site_posts(wp)
            from ..searchdata import load as load_search
            sd = load_search(site.domain)
            rank = lambda k: sd.page_value(corpus[k]["post"]["link"])
            ctx.log(f"[{site.domain}] internal_links: searching {len(corpus)} published posts and pages")
        except Exception as exc:      # fall back to the planner's sources, read one by one
            ctx.log(f"[{site.domain}] internal_links: could not read all posts ({type(exc).__name__}); trying the planned sources only")
            corpus = rank = None
    for job in jobs:
        try:
            rec = (link_one(ctx, site, wp, job, apply, touched, corpus, rank) if job["fix"] == "internal_links"
                   else apply_one(ctx, site, wp, job, apply))
        except NoAccess as exc:
            log.append({"date": str(ctx.day), "url": job["url"], "fix": job["fix"], "result": "no access", "detail": str(exc)})
            break
        except Exception as exc:  # one post failing must not stop the rest
            rec = {"date": str(ctx.day), "url": job["url"], "target": job.get("target"), "fix": job["fix"], "result": "error",
                   "detail": f"{type(exc).__name__}: {str(exc)[:200]}"}
        log.append(rec)
        ctx.log(f"[{site.domain}] {rec['fix']:<11} {rec['result']:<8} {rec['url']} {rec.get('detail', '')}")
        if apply and rec["result"] in ("live", "saved"):
            time.sleep(site.fix_pause)
    hidden = [r["url"] for r in log if r.get("detail") == HIDDEN_FAQ]
    if apply and hidden:
        store.add_action(site.domain, (f"{len(hidden)} posts have" if len(hidden) != 1 else "1 post has") + " FAQPage markup in WordPress that never reaches the live page: "
                         "find the plugin or theme setting that strips <script> from post content, e.g. "
                         f"{hidden[0]}", "fix", ctx.owner, link=hidden[0],
                         evidence=f"{len(hidden)} posts on {ctx.day}", key=f"hidden-faqpage-{site.domain}")
    if apply:
        history = store.read_json(store.data("fixes", f"{site.domain}.json"), []) or []
        store.write_json(store.data("fixes", f"{site.domain}.json"), history + [r for r in log if r["result"] not in ("planned", "deferred")])
    path = store.path("reports", str(ctx.day), "fix-log.csv")
    path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["date", "site", "url", "target", "fix", "result", "detail"], extrasaction="ignore")
        if new_file:
            w.writeheader()
        for r in log:
            w.writerow({**r, "site": site.domain})
    return {"planned": len(jobs), "applied": sum(1 for r in log if r["result"] in ("live", "saved")), "log": log}
