"""Tier A content edits: changes that add no new facts, published without the owner's fact check.

Owner decision (2026-12-08, in chat): edits that add no new facts publish on their own; new facts, health or money
advice and product claims still wait for the owner (docs/control-and-refresh.md "Tier A", engine-contracts C15).
auto_fix kind `content_tier_a`, on WordPress sites whose WP_AUTH_<DOMAIN> secret is set. Called from the refresh
step (aeo/modules/refresh.py) in the morning chain and by `aeo refresh --apply`.

  claims    deterministic, no AI. A sentence of running text that aeo.quality.claims flags as a first-person money
            claim and that also matches OWN_MONEY (a first-person subject, an earning or spending verb and the
            author's own amount: "I've personally spent $12,450", "my site made $847,000 in revenue") is an anchor.
            It goes with its cluster (claim_plan): the other sentences of the same paragraph that state the author's
            own money, income, traffic or growth figure (companion: "Generated $47 in commissions.", "The site was
            making $2,300/month when I got the letter", "charged me $450") and every sentence that leans on a
            removed one (dependent: a subject that points back, "That's", "It's the same", "Then I", "Same"...,
            not advice such as "It is important to..."; "The consultant" after "consultations", "that expense", or a
            verbless scrap like "Different domain."), a short question about it after ("Was it worth it?") and a
            sentence that only announces it before ("Let me be honest about what this cost me."). A paragraph left
            under MIN_PARAGRAPH_WORDS words or made only of verbless scraps goes whole. The page goes to the owner's
            drafts batch instead (refresh draft, source "tier a claims", ops remove_sentences: owner_ops, applied at
            publish by remove_sentences with the same cut, _cut) when the cluster is not clean: an unattributed
            money sentence stays behind ("The .net was making $47K/month"), the story runs on into a neighbouring
            paragraph, a cluster sentence holds markup, or a paragraph to drop holds a link. Never a question, a
            quotation, a hypothetical ("if", "could", "you"), a negation, a disclosure (amount or not), a first-hand
            product purchase told as experience, a third-party figure ("according to", "a survey") or a sentence with a
            link, an image, a shortcode or markup other than inline emphasis; never in a callout, quote, table, list,
            product box or reference list (fixer.prose_paragraphs and the refresh block guards), never under a
            heading such as "Case study" or "Results", never on a page built on its own results ("income report",
            "case study", "how I made"), and at most MAX_REMOVALS a page (more: the owner's call).
  summary   AI (standard tier), only with a drafting provider: 2-3 sentences, at most SUMMARY_MAX_WORDS words, class
            SUMMARY_MARK, after the content's first H1 or at the top (place_summary; never in a page-builder layout,
            never a second one) of a page whose opening does not answer its question (audit issue no_direct_answer,
            re-checked on the post). grounding_problem: every content word (lemmatised), number (number words as
            digits, each in one page sentence with its word), quantity, date, proper noun, brand and URL in the page's
            own text (after the claim removals), no negation the page does not make, no comparative, superlative or
            claim word the page does not use, no first person; and each sentence restates one page sentence or two
            adjacent ones (_aligned: same words, mostly in the page's order, numbers between the same words, the same
            negations, modals and comparatives only from there). Rejected otherwise (no new attempt on that page for
            SUMMARY_RETRY_DAYS, nor for one the owner's drafts had no room for). YMYL pages (is_ymyl: health, safety, toxicity, hormones, sleep, supplements, medical,
            legal, money, finance, earnings; title, H1, address, categories, H2s, body, the summary) and product pages
            or product facts (is_product: reviews, best-of, prices, specs, affiliate links, a price, rating or spec in
            the summary) get claim removals only: their summary becomes a refresh draft for the owner's batch
            approval, counted in the site's drafts per day after the refresh drafts (written last:
            write_owner_drafts). AI calls stay within the site's share of the run's
            budget (refresh.ai_share) and stop after refresh.AI_WALL_SECONDS.
  sections  detection only (section_findings): an empty section, a heading repeated, a table value the text
            contradicts. Listed for the owner (data/tier_a/<domain>.json, the drafts issue), never changed: the
            right value cannot be known without the owner.

Every write: the action-plan check (fixer.validate_plan, fail closed), the post read fresh (WordPress.find, edit
context), the edits computed on that copy, a backup
(backups/<domain>/<id>-<day>-content_tier_a.html.gz), all edits of the page in one save (small engine edits,
docs/google-2026.md: keep_modified with the helper, else counted against non_substantive_daily_cap; never a date),
the record written as `saving` before the save, then a cache-busted live re-check; a page that stops answering 200
(or that showed a bot challenge before and answers an error after) is restored from the backup at once. Holds:
the switch, the site not paused, no Google update hold (updates.evaluation_hold), no save of the post by this
engine (fixer.OWN_HELD, `saved` and `saving` included) or a sibling within fixer.EDIT_HOLD_DAYS, nothing
refresh._busy holds on the page, at most daily_cap pages per site per day (sites.yaml content_tier_a.daily_cap,
default 3). One record per page in data/fixes/<domain>.json; `aeo revert-content <id> --site D` restores the
backup while the post is still exactly what the engine saved (a revert that reads back different may be retried).
"""
from __future__ import annotations

import hashlib
import html as H
import json
import re
import time
from datetime import date, timedelta

from .. import store
from ..sharedlocks import restoring, undo as _lock_undo
from ..config import Site, norm_url
from ..http import fetch, fetch_as, is_challenge
from . import Ctx

KIND = "content_tier_a"
REVERT_KIND = "content_revert"
SUMMARY_MARK = "aeo-summary"
DAILY_CAP = 3
MAX_REMOVALS = 4                 # claim (anchor) sentences on one page at most; more and the page is built on them
MIN_PARAGRAPH_WORDS = 12         # a paragraph left shorter than this after its cluster goes is removed whole
MAX_SHRINK = 0.10                # a page never loses more than this share of its words
SUMMARY_MAX_WORDS = 60
SUMMARY_TRIES = 6                # answer-first summaries asked of the drafting provider per site per run, at most
REEDIT_DAYS = 30                 # a page this engine edited under Tier A is not edited again for this long
SUMMARY_RETRY_DAYS = 30          # a page whose summary failed its checks gets no new AI attempt for this long
NO_CLAIM_DAYS = 30               # v15: a post with no removable claim is not read for claims again for this long, or
                                 # until its modified date or content (the corpus cache's hash) changes (C25.4)
CLAIM_RULES = 1                  # bump when claim_plan's rules change: every remembered "no removable claim" is read again
NO_CLAIM = ("no removable claim: no sentence is a first-person money claim stated as the author's own fact (quoted, "
            "hypothetical, negated, a third party's, a disclosure or a purchase story stay)")
NO_CLAIM_PLACE = ("no removable claim: {n} claim sentence(s) sit where Tier A never cuts (a callout, box, quote, list, "
                  "table, image, affiliate link, shortcode or results section)")
NO_CLAIM_CUT = "no removable claim: the claim sentences cannot be cut without breaking their paragraph"
RECHECK_WAIT = 3
# saves attempted today (a crash after "saving" still counts): the daily cap
ATTEMPTS = ("saving", "live", "saved", "unverified", "unconfirmed", "reverted", "revert_failed", "interrupted")
DONE = ("live", "saved", "unverified", "unconfirmed")

# ---------------- YMYL ----------------

YMYL = re.compile(
    r"\b(?:health|healthy|medical|medicine|medications?|disease|illness|symptoms?|diagnos\w*|treatments?|cure|therapy|"
    r"doctors?|vets?|veterinar\w*|injur\w*|pain|pregnan\w*|diabet\w*|cancer|blood pressure|cholesterol|anxiety|"
    r"depression|mental health|allerg\w*|infections?|weight[- ]loss|lose weight|losing weight|fat[- ]loss|burn(?:ing)? fat|"
    r"diets?|dieting|keto|fasting|calories?|nutrition\w*|supplements?|vitamins?|creatine|collagen|probiotics?|"
    r"protein powders?|detox|pills?|drugs?|dosage|cbd|financ\w*|invest\w*|stocks?|crypto\w*|bitcoin|trading|"
    r"retirement|401k|ira|loans?|mortgages?|credit cards?|credit scores?|debt|tax|taxes|insurance|make money|"
    r"making money|earn money|earning money|earnings|income|passive income|side hustles?|salary|"
    # review 2026-12-08: safety, toxicity, side effects, remedies, hormones, sleep and every money word
    r"toxic\w*|poison\w*|venom\w*|safe|safety|unsafe|hazard\w*|dangers?|dangerous|side[- ]effects?|remed(?:y|ies)|"
    r"hormon\w*|testosterone|estrogen|sleep\w*|insomnia|dos(?:e|es|ing)|disease\w*|viral|virus\w*|hantavirus|"
    r"bacteri\w*|salmonella|parasit\w*|ticks?|fleas?|rabies|lyme|pre[- ]?workout|steroids?|"
    r"supplement\w*|boosters?|fertility|menopause|pregnancy|infant|child safety|whelping|vaccin\w*|surger\w*|"
    r"spay\w*|neuter\w*|seizures?|emergenc\w*|breathing problems?|"
    r"pets? safety|money|wealth|earn\w*|profit\w*|revenue|commissions?|payouts?|wages?|"
    r"legal|lawyers?|lawsuits?)\b", re.I)
# H2s guard a page only through these strongest topic words (a passing "safe" or "budget" heading is not the topic)
YMYL_HEADING = re.compile(
    r"\b(?:dosage|dos(?:e|es|ing)|side[- ]effects?|toxic\w*|poison\w*|medications?|drug interactions?|"
    r"investment returns?|rodenticides?)\b", re.I)


def is_ymyl(title: str = "", h1: str = "", url: str = "", categories=(), headings=(), body: str = "",
            summary: str = "") -> tuple[bool, str]:
    """(True, the matched term) when the page's topic is a health, safety, toxicity, weight loss, supplement, medical,
    legal, finance, investing or earnings one: named in its title, H1, address path or category names, or by one of
    the strongest terms (YMYL_HEADING) in an H2; or when the summary drafted for it names such a topic. Body text is
    not read (owner decision 2026-12-08: the guard is about the page's topic and what the summary says, because every
    summary word must already be on the page). `body` is accepted for callers and ignored."""
    from urllib.parse import urlsplit
    path = urlsplit(url or "").path.replace("-", " ").replace("_", " ").replace("/", " ")
    hay = " | ".join([str(title or ""), str(h1 or ""), path, *[str(c) for c in categories or ()], str(summary or "")])
    m = YMYL.search(hay)
    if m:
        return True, m.group(0).lower()
    for h in headings or ():
        m = YMYL_HEADING.search(str(h))
        if m:
            return True, f"{m.group(0).lower()} (heading)"
    return False, ""


# product, review and price pages: a summary there would state product facts, so the owner checks it
PRODUCT_PAGE = re.compile(r"\b(?:reviews?|reviewed|best|top \d+|vs\.?|versus|compar\w*|alternatives?|prices?|pricing|"
                          r"cheap\w*|deals?|coupons?|discounts?|buy|buying|specs?|specifications?|ratings?)\b", re.I)
# a summary that recommends, not just describes, is a product claim on any page
RECOMMEND = re.compile(r"\b(?:best|should buy|must[- ]have|recommend\w*|top pick|worth (?:it|buying|the money))\b", re.I)
RATING = re.compile(r"\b\d(?:\.\d)?\s*(?:/|out of)\s*(?:5|10)\b|\bstars?\b|\brat(?:ed|ing|ings)\b|\bscore[sd]?\b", re.I)
SPEC = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:mah|w|watts?|v|volts?|gb|tb|mb|ghz|mhz|hz|psi|mph|rpm|oz|ounces?|lbs?|"
                  r"pounds?|kg|g|grams?|mm|cm|inch(?:es)?|in|ft|feet|gallons?|liters?|litres?|ml|l|hours?|hrs?|"
                  r"btu|db|lumens?|mp|fps|k)\b", re.I)


def is_product(title: str = "", h1: str = "", url: str = "", raw: str = "", summary: str = "") -> tuple[bool, str]:
    """(True, why) for a review, comparison, best-of, price or spec page (title, H1, address), or a summary that states a
    price, a rating, a spec or a recommendation: product claims wait for the owner. Affiliate links elsewhere on a page do
    not make it a product page (owner decision 2026-12-08); `raw` is accepted for callers and ignored."""
    from urllib.parse import urlsplit
    path = urlsplit(url or "").path.replace("-", " ").replace("_", " ").replace("/", " ")
    m = PRODUCT_PAGE.search(" | ".join([str(title or ""), str(h1 or ""), path]))
    if m:
        return True, f"a product page ({m.group(0).lower()!r})"
    s = summary or ""
    for rx, what in ((MONEY_RE, "a price"), (RATING, "a rating"), (SPEC, "a spec"), (RECOMMEND, "a recommendation")):
        hit = rx.search(s)
        if hit:
            return True, f"the summary states {what} ({hit.group(0)!r})"
    return False, ""


# ---------------- claims ----------------

_PRONOUN = r"(?:I|I've|I'd|I'm|[Ww]e|[Ww]e've|[Ww]e'd)"
_EARN = (r"(?:made|make|earned|earn|generated|grossed|netted|banked|cleared|profited|brought in|pulled in|took home|"
         r"pocketed)")
_SPEND = r"(?:spent|invested|paid|lost|wasted|blew)"
_MONEY = r"(?:[$€£]\s?\d[\d,]*(?:\.\d+)?\s?(?:k|m|million|billion|thousand)?\b|\b\d[\d,]*(?:\.\d+)?\s?(?:k|m|million|billion|thousand)?\s?(?:usd|eur|gbp|dollars|euros)\b)"
_OWNED = (r"(?:site|sites|blog|blogs|website|websites|business|store|shop|channel|campaigns?|funnel|strateg(?:y|ies)|course|"
          r"newsletter|agency|portfolio|account|email list|list)")
_ADVERB = r"(?:have|had|has|personally|just|already|now|also|finally|once|actually|literally|alone|then|easily|quickly|since)"
OWN_MONEY = re.compile(
    rf"\b{_PRONOUN}\s+(?:{_ADVERB}\s+){{0,3}}(?:{_EARN}|{_SPEND})\b[^.!?]{{0,90}}?{_MONEY}"
    rf"|\b(?:[Mm]y|[Oo]ur)\s+(?:[\w-]+\s+){{0,3}}?{_OWNED}\s+(?:{_ADVERB}\s+){{0,2}}(?:{_EARN}|generates?|earns?|makes?)\b"
    rf"[^.!?]{{0,90}}?{_MONEY}")
QUOTE_CHARS = ('"', "“", "”", "«", "»", "„")
HYPOTHETICAL = re.compile(r"\b(?:if|imagine|suppose|supposing|let's say|say you|for example|for instance|e\.g|example|"
                          r"could|would|might|can|will|goal|aim|target|plan|planning|hope|hoping|want|wanted|dream|"
                          r"projected|potential(?:ly)?|estimated?|forecast|average|typical(?:ly)?|you|your)\b", re.I)
NEGATION = re.compile(r"\b(?:not|never|no|without|nothing)\b|n't\b", re.I)
THIRD_PARTY = re.compile(r"\b(?:according to|study|studies|survey|surveys|report|reports|reported|research|researchers|"
                         r"statista|data (?:from|shows?)|on average|analysts?|clients?|customers?|students?|readers?|"
                         r"members?|users?|people)\b", re.I)
# a page built on its own results: its claims are the subject, the owner decides
OWN_RESULTS_PAGE = re.compile(r"income report|earnings report|case study|how i (?:made|earned|grew|built|went|got)|"
                              r"my (?:journey|story|first|results)|results report|experiment", re.I)
# a section whose subject is someone's results or proof
RESULTS_HEADING = re.compile(r"case stud|example|results?\b|proof|income|earnings|testimonial|success stor|"
                             r"what (?:readers|students|clients|customers) say", re.I)
INLINE_OK = {"strong", "em", "b", "i", "u", "mark", "span"}
ENTITY = re.compile(r"&(#\d+|#x[0-9a-fA-F]+|[A-Za-z][A-Za-z0-9]*);")
# a disclosure states the author's commission so readers can judge the page: it stays, amount or not (review 2026-12-08)
DISCLOSURE_ANY = re.compile(r"\bdisclos\w*|\btransparen\w*|full disclosure|affiliate (?:link|commission)s?", re.I)
# a first-hand purchase of a product, told as experience with it ("We spent $1,200 on the espresso machine and it still
# works", "I paid $499 for the Pro license, which includes..."): product experience, not a money result
PURCHASE = re.compile(
    rf"\b(?:spent|paid)\s+(?:about\s+|around\s+|roughly\s+|nearly\s+|almost\s+|over\s+|just\s+)?{_MONEY}\s+(?:on|for)\s+"
    r"(?:the|this|that|my|our|a|an|these|those)\s+(?:[\w-]+\s+){0,3}?[\w-]+(?:\s*,\s*|\s+)(?:and\s+|but\s+)?"
    r"(?:it|they|which|that|the\s+[\w-]+)\s+(?:still\s+|has\s+|have\s+|had\s+)?"
    r"(?:works?|worked|working|lasts?|lasted|runs?|ran|running|includes?|included|holds?|held|came|comes|is|was|are|"
    r"were|has|have|had|paid for itself|broke|died|failed)\b", re.I)
PURCHASE_RESULT = re.compile(r"\b(?:making|made|earn\w*|generat\w*|revenue|income|profits?|commissions?|sales)\b", re.I)


def disclosure(s: str) -> bool:
    from .. import quality
    return bool(quality.DISCLOSURE.search(s) or DISCLOSURE_ANY.search(s))


def purchase(s: str) -> bool:
    """A first-hand product purchase told as experience with the product (kept whatever the amount)."""
    return bool(PURCHASE.search(s)) and not PURCHASE_RESULT.search(s)


def high_confidence(sentence: str) -> bool:
    """A first-person money claim made as the author's own fact: flagged by quality.claims (kind money) and by
    OWN_MONEY, and none of the exclusions (question, quotation, hypothetical, negation, third party, disclosure,
    a product purchase told as experience)."""
    from .. import quality
    s = " ".join(str(sentence or "").replace("’", "'").replace("‘", "'").split())
    if len(s) < 12 or s.endswith("?") or any(q in s for q in QUOTE_CHARS) or s[:1] in ("'",):
        return False
    if disclosure(s) or HYPOTHETICAL.search(s) or NEGATION.search(s) or THIRD_PARTY.search(s) or purchase(s):
        return False
    if not OWN_MONEY.search(s):
        return False
    return any(c.get("kind") == "money" for c in quality.claims(s))


def sentences(text: str) -> list[tuple[int, int]]:
    """Sentence spans of normalized visible text: ends at . ! ? (and a closing quote or bracket) before a capital or
    the end, never after an abbreviation or an initial (fixer.SENTENCE_END, fixer.ABBREVIATION)."""
    from .fixer import ABBREVIATION, SENTENCE_END
    out, n = [], len(text)
    start = 0
    while start < n and text[start] == " ":
        start += 1
    for m in SENTENCE_END.finditer(text):
        # an abbreviation or initial is at most 6 characters long: search only the end of the text (the same match as
        # on text[:m.start()]: \b and ^ still see the characters before pos), never the whole prefix per sentence
        if m.end() <= start or ABBREVIATION.search(text, max(0, m.start() - 16), m.start()):
            continue
        out.append((start, m.end()))
        start = m.end()
        while start < n and text[start] == " ":
            start += 1
    end = len(text.rstrip())
    if start < end:
        out.append((start, end))
    return out


def _raw_end(raw: str, at: int) -> int:
    """The raw index just after the visible character that starts at `at` (an entity counts whole)."""
    m = ENTITY.match(raw, at) if raw[at:at + 1] == "&" else None
    return at + len(m.group(0)) if m else at + 1


def _inline_balanced(masked_span: str) -> bool:
    """Only inline emphasis tags in the span, each opened and closed inside it."""
    from .refresh import TAGS, VOID
    stack: list[str] = []
    for m in TAGS.finditer(masked_span):
        closing, name, selfc = m.group(1), m.group(2).lower(), m.group(3)
        if name not in INLINE_OK or name in VOID or selfc:
            return False
        if closing:
            if not stack or stack[-1] != name:
                return False
            stack.pop()
        else:
            stack.append(name)
    return not stack


EMPTY_INLINE = re.compile(r"<(strong|em|b|i|u|mark|span)\b[^>]*>\s*</\1\s*>", re.I)
PLAIN_WRAPPERS = {"div", "section", "article", "main"}
BOXY = re.compile(r"box|product|review|quote|faq|card|note|toc|author|bio|disclos|disclaim|column|media|testimonial|rating|pros|cons|verdict|"
                  r"table|summary|callout|tip|alert|notice|highlight|takeaway|warning|info", re.I)


def _wrapped(raw: str, masked: str, pos: int) -> str:
    """Why the element starting at `pos` sits inside something other than running text ('' when it does not): any
    enclosing element but a plain div, section, article or main, or one of those with a box-like class or a style."""
    from .fixer import CALLOUT_CLASS, CALLOUT_STYLE
    from .refresh import TAGS, VOID
    stack: list[tuple[str, str]] = []
    for m in TAGS.finditer(masked, 0, pos):
        closing, name, selfc = m.group(1), m.group(2).lower(), m.group(3)
        if name in VOID or selfc:
            continue
        if closing:
            for i in range(len(stack) - 1, -1, -1):
                if stack[i][0] == name:
                    del stack[i:]
                    break
        elif name != "p":
            stack.append((name, raw[m.start():m.end()]))   # the mask blanks attribute values: read them in raw
        # an unclosed <p> before this one is closed by it (HTML's rule): never an ancestor
    for name, tag in stack:
        if name not in PLAIN_WRAPPERS:
            return f"inside <{name}>"
        if CALLOUT_CLASS.search(tag) or CALLOUT_STYLE.search(tag) or (re.search(r"\b(class|id)\s*=", tag, re.I) and BOXY.search(tag)) \
                or re.search(r"\bstyle\s*=", tag, re.I):
            return f"inside a styled or boxed <{name}>"
    return ""


_N = lambda s: " ".join(str(s or "").replace("’", "'").replace("‘", "'").split())
AUTHOR = re.compile(r"\bI(?:'m|'ve|'d|'ll)?\b|\b(?:[Mm]e|[Mm]y|[Mm]ine|[Mm]yself|[Ww]e|[Ww]e're|[Ww]e've|[Ww]e'd|[Oo]ur|"
                    r"[Oo]urs|us)\b")
THIRD_PERSON = re.compile(r"\b(?:[Hh]e|[Ss]he|[Hh]is|[Hh]er|[Hh]im|[Hh]ers|[Tt]hey|[Tt]heir|[Tt]hem)\b"
                          r"|\b(?!(?:It|That|Here|There|What|Let|He|She|Who|This|Where|How|Today|Everyone|Nobody|"
                          r"Everything|Nothing|Now)'s\b)[A-Z][\w.-]+'s\b")
MONEY_RE = re.compile(_MONEY, re.I)
_COUNT_NOUN = (r"(?:visitors?|visits|pageviews?|page views|sessions|subscribers?|followers?|sales|clicks|leads|orders|"
               r"downloads|sign-?ups?|backlinks)")
COUNT_RE = re.compile(rf"\b\d[\d,]*(?:\.\d+)?\s?(?:k|m)?\+?\s+(?:[a-z-]+\s+)?{_COUNT_NOUN}\b", re.I)
PERCENT = re.compile(r"\d\s?(?:%|percent\b)", re.I)
GROWTH = re.compile(r"\b(?:revenue|income|traffic|growth|grew|grow|increased?|jumped|boosted|conversions?|profits?|sales|"
                    r"roi|margin|earnings|commissions?)\b", re.I)
INCOME_WORD = re.compile(r"\b(?:revenue|income|commissions?|profits?|earnings|sales|salary|payouts?|paychecks?)\b", re.I)
SUBJECTLESS = re.compile(r"^(?:Generated|Made|Earned|Grossed|Netted|Banked|Cleared|Profited|Pocketed|Spent|Invested|Paid|"
                         r"Lost|Wasted|Blew|Grew|Doubled|Tripled|Hit|Reached)\b")
LABEL_FIGURE = re.compile(r"^[A-Z][\w ]{0,24}:\s*[$€£]?\d")
RESULT_VERB = re.compile(r"\b(?:mak(?:e|es|ing)|made|earn(?:s|ed|ing)?|generat\w*|gross\w*|nett?ed|lost|spent|paid|pulled|"
                         r"brought|revenue|income|profits?|commissions?|worth|sold|cost me|bank(?:ed)?)\b", re.I)
BACKREF = re.compile(r"^(?:That|This|These|Those|It's|It|Its|Which|Such|Same|Then|So|And|But|Both|Hence|Thus|"
                     r"After that|Afterwards)\b")
# "It" with no referent: advice, not a back reference ("It is important to compare plans", "It pays to wait")
DUMMY_IT = re.compile(
    r"^It(?:'s| is| was| can be| may be| might be| will be| would be)\s+(?:(?:also|always|often|usually|still|very|really|"
    r"so|quite|not|more|most|much|just|generally|probably)\s+)*(?:important|essential|crucial|vital|key|best|better|wise|"
    r"smart|easy|easier|hard|harder|difficult|possible|impossible|worth|necessary|helpful|useful|common|normal|ok|okay|"
    r"fine|tempting|true|likely|unlikely|recommended|advisable|safe|safer|good|a good idea|a bad idea|a mistake|no "
    r"surprise|no secret|clear|obvious|time|up to you)\b"
    r"|^It (?:helps|pays|makes sense|takes|depends|turns out|seems|appears)\b")
# after a connective, the author's story or a pronoun that points back
CONTINUES = re.compile(r"(?:I|I'm|I've|I'd|we|We|we've|We've|my|My|our|Our|me|it|It|it's|It's|that|That|this|This|they|"
                       r"They|those|Those)\b")
DEMONSTRATIVE = re.compile(r"\b(?:that|this|those|these)\s+(?:expense|money|mistake|costs?|amount|lesson|investment|loss(?:es)?|"
                           r"experience|journey|tests?|experiment|figure|number|results?|spend|budget)\b", re.I)
VERBISH = re.compile(r"\b(?:is|are|was|were|be|been|being|am|has|have|had|do|does|did|can|could|will|would|shall|should|may|"
                     r"might|must|get|gets|got|go|goes|went|make|makes|made|need|needs|want|wants|use|uses|try|take|took|"
                     r"see|saw|know|knew|feel|felt|start|stop|keep|let|give|gave|find|found|work|works|learn|"
                     r"skip|pick|buy|read|check|look)\b|n't\b|'(?:s|re|ve|ll|m|d)\b|\b[a-z]{3,}(?:ed|ing)\b", re.I)
WORD = re.compile(r"[A-Za-z0-9][\w'-]*")


def _figure(s: str) -> bool:
    """The sentence states a money amount, a count of visitors, subscribers, sales and the like, or a percentage of
    growth, income or traffic."""
    return bool(MONEY_RE.search(s) or COUNT_RE.search(s) or (PERCENT.search(s) and GROWTH.search(s)))


def _not_own(s: str) -> bool:
    """Someone else's figure, the reader's, a hypothetical, a disclosure, a quotation or a product purchase told as
    experience."""
    return bool(s[:1] in QUOTE_CHARS or s[:1] == "'" or THIRD_PARTY.search(s) or THIRD_PERSON.search(s)
                or HYPOTHETICAL.search(s) or disclosure(s) or purchase(s))


def companion(sentence: str) -> bool:
    """A sentence beside a claim that states the author's own money, income, traffic or growth figure: first person
    ("I had 347 subscribers", "charged me $450", "That's 17% of my revenue"), no subject ("Generated $47 in
    commissions.") or a label ("First month: $8,400 in commissions.")."""
    s = _N(sentence)
    if not _figure(s) or _not_own(s):
        return False
    return bool(AUTHOR.search(s) or SUBJECTLESS.match(s) or (LABEL_FIGURE.match(s) and (INCOME_WORD.search(s) or COUNT_RE.search(s))))


def unattributed(sentence: str) -> bool:
    """A money result whose owner the text does not say ("The .net was making $47K/month"): maybe the author's, so
    the cluster is not clean without the owner."""
    s = _N(sentence)
    return bool(MONEY_RE.search(s) and RESULT_VERB.search(s) and not companion(s) and not _not_own(s))


def _backref(s: str) -> bool:
    """The sentence's subject points back at what came before: "It's the same one...", "That hurt", "This is why",
    "Same content.", "Then I found...", "So it made sense". Not ordinary advice: "It is important to compare plans",
    "These tools are free", "Then compare the plans", "But most readers can start free"."""
    m = BACKREF.match(s)
    if not m:
        return False
    head = m.group(0)
    rest = s[m.end():].lstrip(" ,")
    nxt = (WORD.match(rest) or [""])[0] if rest else ""
    if head in ("It", "It's", "Its"):
        return not DUMMY_IT.match(s)
    if head in ("That", "This", "These", "Those", "Both"):
        # a pronoun ("That's", "This is why", "That hurt.") or the author's story ("This alone cost me"), not a
        # determiner before a plain noun ("These tools are free")
        return (not nxt or s[m.end():m.end() + 1] == "'" or bool(VERBISH.fullmatch(nxt)) or bool(AUTHOR.search(s))
                or len(WORD.findall(s)) <= 3)
    if head in ("Which", "Such", "Same"):
        return True
    # a connective: the story goes on ("Then I found", "So it made sense"), not advice ("Then compare the plans")
    return bool(CONTINUES.match(rest))


def dependent(sentence: str, removed: str) -> bool:
    """The sentence leans on the removed one before it: a subject that points back ("That", "It", "Same", "Then I"...,
    _backref), "that expense", "The consultant" after "consultations", or a verbless scrap ("Different domain.")."""
    s = _N(sentence)
    if _backref(s) or DEMONSTRATIVE.search(s):
        return True
    m = re.match(r"The\s+([A-Za-z]{4,})", s)
    if m:
        stem = m.group(1).lower()[:6]
        if any(w.lower()[:len(stem)] == stem for w in re.findall(r"[A-Za-z]{4,}", _N(removed))):
            return True
    return len(WORD.findall(s)) <= 4 and not VERBISH.search(s)


ANNOUNCE = re.compile(r"\b(?:let me|let's|i'll|i will|here(?:'s| is| are)|to be (?:honest|transparent|upfront|frank)|"
                      r"honest(?:ly)?|frank(?:ly)?|the truth|the (?:real )?(?:numbers?|figures?|math|breakdown|cost))\b", re.I)
ANNOUNCED = re.compile(r"\b(?:cost\w*|money|spen[dt]\w*|paid|pay\w*|earn\w*|made|income|revenue|profits?|numbers?|"
                       r"figures?|budget|price\w*|breakdown|invest\w*|losses|lost)\b", re.I)


def lead_in(sentence: str) -> bool:
    """A sentence that only announces the claim after it ("Let me be honest about what this cost me.", "Here are the
    numbers:"): left alone it would announce nothing."""
    s = _N(sentence)
    if s.endswith("?") or _figure(s) or len(WORD.findall(s)) > 15:
        return False
    return s.rstrip().endswith(":") or bool(ANNOUNCE.search(s) and ANNOUNCED.search(s))


def stranded_question(sentence: str) -> bool:
    """A short question about the removed claim ("Was it worth it?"): it has nothing left to ask about."""
    s = _N(sentence)
    return s.endswith("?") and len(WORD.findall(s)) <= 8 and bool(
        re.search(r"\b(?:it|that|this|those|these|worth|why|so)\b", s, re.I))


def cluster(sents: list[str], anchors: set[int]) -> set[int]:
    """The sentences of one paragraph that go with its claims: the anchors, the author's own figures beside them
    (companion), every sentence that leans on a removed one (dependent) or only asks about it (stranded_question),
    and a sentence that only announces a removed figure (lead_in)."""
    n = len(sents)
    gone = set(anchors) | {k for k in range(n) if companion(sents[k])}
    for k in range(1, n):
        if k not in gone and k - 1 in gone and (dependent(sents[k], sents[k - 1]) or stranded_question(sents[k])):
            gone.add(k)
    for k in sorted(gone):
        if k - 1 >= 0 and k - 1 not in gone and lead_in(sents[k - 1]):
            gone.add(k - 1)
    return gone


BR = re.compile(r"<br\s*/?>\s*", re.I)
BR_END = re.compile(r"<br\s*/?>\s*$", re.I)


def _cut(raw: str, masked: str, p: dict, ks) -> dict:
    """The raw edit that removes sentences `ks` of paragraph `p` (the same cut for Tier A's own saves and for an
    approved owner draft, op remove_sentences): {"start", "end", "replacement", "sentences", "paragraph_before",
    "paragraph_after", "paragraph_removed", "markup": [sentences that hold markup, not cut], "drop_link": bool}.
    A line break between two kept lines stays one; a paragraph left under MIN_PARAGRAPH_WORDS words, or made only of
    verbless scraps, goes whole."""
    from . import refresh as R
    from .fixer import SHORTCODE, mask
    s, e, text, pos = p["s"], p["e"], p["text"], p["pos"]
    cuts, markup = [], []
    for k in sorted(ks):
        a, z = p["sents"][k]
        ra, rb = pos[a], _raw_end(raw, pos[z - 1])
        if not (s <= ra < rb <= e) or not _inline_balanced(masked[ra:rb]) or SHORTCODE.search(masked[ra:rb]):
            markup.append(text[a:z])
            continue
        cuts.append((ra, rb, text[a:z]))
    spans = []
    for ra, rb, _ in cuts:
        tail = rb
        while tail < e and raw[tail] in " \t\r\n":
            tail += 1
        lead = ra
        while lead > s and raw[lead - 1] in " \t\r\n":
            lead -= 1
        br = BR.match(raw, tail)
        if br and br.end() <= e and (lead == s or BR_END.search(raw[s:lead])):
            tail = br.end()                    # "line<br>CLAIM<br>line": one line break stays, not two
        rest = R.visible(raw, tail, e, masked)[0].strip()
        if rest:
            spans.append([ra, tail])
        else:                                  # the paragraph's last sentence: the space (and line break) before it go
            head = lead
            m = BR_END.search(raw[s:head])
            if m:
                head = s + m.start()
                while head > s and raw[head - 1] in " \t\r\n":
                    head -= 1
            spans.append([head, rb])
    merged: list[list[int]] = []
    for a, z in sorted(spans):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], z)
        else:
            merged.append([a, z])
    new_inner = raw[s:e]
    for a, z in reversed(merged):
        new_inner = new_inner[:a - s] + new_inner[z - s:]
    prev = None
    while prev != new_inner:
        prev, new_inner = new_inner, EMPTY_INLINE.sub("", new_inner)
    if new_inner != raw[s:e]:              # an emptied <strong> leaves the space after it: never a new leading space
        if raw[s:s + 1] not in " \t\r\n":
            new_inner = new_inner.lstrip()
        if raw[e - 1:e] not in " \t\r\n":
            new_inner = new_inner.rstrip()
    before = text.strip()
    after = R.visible(new_inner)[0].strip()
    empty = not re.search(r"[A-Za-z0-9]", after)
    scraps = all(len(WORD.findall(after[a:z])) <= 4 and not VERBISH.search(after[a:z]) for a, z in sentences(after))
    drop = empty or len(WORD.findall(after)) < MIN_PARAGRAPH_WORDS or scraps
    drop_link = drop and not empty and any(m.group(2).lower() not in INLINE_OK for m in R.TAGS.finditer(mask(new_inner)))
    if drop:
        b, pm = p["b"], p["pm"]
        lo, hi = (b.start, b.end) if b is not None else (pm.start(), pm.end())
        while hi < len(raw) and raw[hi] in " \t\r\n":
            hi += 1
        edit = (lo, hi, "")
    else:
        edit = (s, e, new_inner)
    return {"start": edit[0], "end": edit[1], "replacement": edit[2], "sentences": [c[2] for c in cuts],
            "paragraph_before": before, "paragraph_after": "" if drop else after, "paragraph_removed": drop,
            "markup": markup, "drop_link": drop_link, "hrefs": R._hrefs(raw[s:e]) if drop else [], "left": after}


def _paragraphs(raw: str, masked: str, tree, heads) -> list[dict]:
    """Every paragraph of running text in order: {"pm", "s", "e", "b", "text", "pos", "sents", "eligible"}.
    Eligible: Tier A may cut inside it (no callout, image, affiliate link, shortcode, box, quote, list, table or
    results section)."""
    from . import refresh as R
    from .fixer import CALLOUT_CLASS, CALLOUT_STYLE, SHORTCODE, prose_paragraphs
    out = []
    for pm, ok in prose_paragraphs(raw, masked):
        attrs, (s, e) = raw[pm.start(1):pm.end(1)], pm.span(2)
        inner = raw[s:e]
        eligible = ok and not (CALLOUT_CLASS.search(attrs) or CALLOUT_STYLE.search(attrs) or SUMMARY_MARK in attrs
                               or R.IMAGE.search(inner) or R.has_affiliate(inner) or SHORTCODE.search(masked[s:e])
                               or _wrapped(raw, masked, pm.start()))
        b = R.block_at(tree, pm.start())
        if eligible and b is not None:
            if b.name != "paragraph":
                eligible = False
            else:
                try:
                    R._check_block_ancestors(raw, b, "paragraph", "")
                except R.RefreshError:
                    eligible = False
        above = [t for at, t in heads if at < pm.start()]
        if above and RESULTS_HEADING.search(above[-1]):
            eligible = False
        text, pos = R.visible(raw, s, e, masked)
        out.append({"pm": pm, "s": s, "e": e, "b": b, "text": text, "pos": pos, "sents": sentences(text),
                    "eligible": eligible})
    return out


def owner_ops(edits: list[dict]) -> list[dict]:
    """The claim plan's edits as refresh ops for the owner's drafts batch: one remove_sentences op per paragraph,
    which publish re-runs on the fresh post with the same cut (_cut), so the owner approves exactly what the preview
    showed. `match` is the whole removed text; a paragraph dropped whole may take its links (allow_drop)."""
    return [{"op": "remove_sentences", "match": r["match"], "paragraph_before": r["paragraph_before"],
             "sentences": list(r["sentences"]), "paragraph_after": r["paragraph_after"],
             "paragraph_removed": r["paragraph_removed"], "required": True,
             "allow_drop": list(dict.fromkeys(r.get("hrefs") or [])) if r["paragraph_removed"] else []}
            for r in edits]


def remove_sentences(raw: str, op: dict) -> str:
    """Refresh op remove_sentences (an approved "tier a claims" draft): in the one paragraph of running text whose
    visible text is still exactly `paragraph_before`, cut `sentences` with the same raw cut Tier A uses on its own
    (_cut). The paragraph changed since the draft: Stale (redrafted, never forced). A cut that would leave other text
    than the draft showed, or a sentence that now holds markup: RefreshError."""
    from . import refresh as R
    from .fixer import mask
    before = R.norm_text(op.get("paragraph_before") or "")
    want = [R.norm_text(t) for t in op.get("sentences") or []]
    if not before or not want or not all(want):
        raise R.RefreshError("remove_sentences needs paragraph_before and sentences")
    masked = mask(raw)
    heads = [(m.start(), R.visible(raw, m.start(), m.end(), masked)[0].strip()) for m in R.HEADING.finditer(masked)]
    paras = [p for p in _paragraphs(raw, masked, R.blocks(raw), heads) if R.norm_text(p["text"]) == before]
    if not paras:
        raise R.Stale(f"the paragraph is not on the post as the draft read it (edited since?): {before[:60]!r}")
    if len(paras) > 1:
        raise R.RefreshError(f"{len(paras)} paragraphs read: {before[:60]!r}")
    p = paras[0]
    if not p["eligible"]:
        raise R.RefreshError(f"the paragraph sits where Tier A never edits (a box, quote, list, table, link or results "
                             f"section): {before[:60]!r}")
    said = [R.norm_text(p["text"][a:z]) for a, z in p["sents"]]
    ks: list[int] = []
    for t in want:
        k = next((i for i, x in enumerate(said) if x == t and i not in ks), None)
        if k is None:
            raise R.Stale(f"sentence not in the paragraph: {t[:60]!r}")
        ks.append(k)
    cut = _cut(raw, masked, p, ks)
    if cut["markup"]:
        raise R.RefreshError(f"a sentence to remove now holds a link or other markup: {cut['markup'][0][:60]!r}")
    if bool(cut["paragraph_removed"]) != bool(op.get("paragraph_removed")) or (
            "paragraph_after" in op and R.norm_text(cut["paragraph_after"]) != R.norm_text(op.get("paragraph_after") or "")):
        raise R.RefreshError("the cut would leave other text than the draft showed")
    if cut["paragraph_removed"]:
        R._guard_removed(raw[cut["start"]:cut["end"]], op)
    return raw[:cut["start"]] + cut["replacement"] + raw[cut["end"]:]


def claim_plan(raw: str, title: str = "") -> dict:
    """The claim clusters on this post (module docstring): {"edits": raw edits [{"start", "end", "replacement",
    "sentences", "anchors", "paragraph_before", "paragraph_after", "paragraph_removed", "match" (the whole removed
    text), "hrefs" (the links of a paragraph dropped whole)}] that never overlap, "why": why nothing may go ('' when
    something may), "owner": reasons the page needs the owner instead (the edits are then only a proposal, as
    owner_ops)}."""
    from . import refresh as R
    from .fixer import mask
    if OWN_RESULTS_PAGE.search(title or ""):
        return {"edits": [], "why": "the page is about its own results (its title): the owner decides about its claims", "owner": []}
    masked = mask(raw)
    tree = R.blocks(raw)
    heads = [(m.start(), R.visible(raw, m.start(), m.end(), masked)[0].strip()) for m in R.HEADING.finditer(masked)]
    paras = _paragraphs(raw, masked, tree, heads)
    placed = 0                          # claim sentences in paragraphs Tier A never cuts (the refusal's reason)
    for p in paras:
        p["anchors"] = {i for i, (a, z) in enumerate(p["sents"]) if p["eligible"] and high_confidence(p["text"][a:z])}
        if not p["eligible"]:
            placed += sum(1 for a, z in p["sents"] if high_confidence(p["text"][a:z]))
    out: list[dict] = []
    owner: list[str] = []

    def adjacent(i: int, j: int) -> bool:
        if not (0 <= j < len(paras)):
            return False
        lo, hi = sorted((paras[i]["pm"].end(), paras[j]["pm"].start()))
        return not R.HEADING.search(masked, lo, hi) if lo <= hi else False

    def says(p: dict, k: int) -> str:
        a, z = p["sents"][k]
        return p["text"][a:z]

    anchors_total = 0
    for i, p in enumerate(paras):
        if not p["anchors"]:
            continue
        anchors_total += len(p["anchors"])
        n = len(p["sents"])
        gone = cluster([says(p, k) for k in range(n)], p["anchors"])
        left = [k for k in range(n) if k not in gone]
        for k in left:
            if unattributed(says(p, k)):
                owner.append(f"a money figure with no clear owner stays beside the claim: \"{says(p, k)[:100]}\"")
        cut = _cut(raw, masked, p, gone)
        for t in cut["markup"]:
            owner.append(f"a sentence of the claim holds a link or other markup: \"{t[:100]}\"")
        # the story runs on into a neighbouring paragraph
        for j in (i - 1, i + 1):
            if adjacent(i, j) and not paras[j]["anchors"]:
                q = paras[j]
                hit = next((q["text"][a:z] for a, z in q["sents"] if companion(q["text"][a:z])), "")
                if hit:
                    owner.append(f"the claim continues in the {'previous' if j < i else 'next'} paragraph: \"{hit[:100]}\"")
        if (n - 1) in gone and adjacent(i, i + 1) and paras[i + 1]["sents"]:
            a, z = paras[i + 1]["sents"][0]
            if dependent(paras[i + 1]["text"][a:z], says(p, n - 1)):
                owner.append(f"the next paragraph leans on a removed sentence: \"{paras[i + 1]['text'][a:z][:100]}\"")
        if 0 in gone and adjacent(i, i - 1) and paras[i - 1]["text"].rstrip().endswith(":"):
            owner.append("the previous paragraph introduces a removed sentence")
        if not cut["sentences"]:
            continue
        if cut["drop_link"]:
            owner.append(f"the paragraph left would be too short to keep but holds a link or other markup: \"{cut['left'][:100]}\"")
        out.append({"start": cut["start"], "end": cut["end"], "replacement": cut["replacement"],
                    "sentences": cut["sentences"], "anchors": len(p["anchors"]),
                    "paragraph_before": cut["paragraph_before"], "paragraph_after": cut["paragraph_after"],
                    "paragraph_removed": cut["paragraph_removed"], "match": " ".join(cut["sentences"]),
                    "hrefs": cut["hrefs"]})
    if anchors_total > MAX_REMOVALS:
        return {"edits": [], "why": f"{anchors_total} claim sentences: the page is built on them, the owner decides",
                "owner": []}
    why = ""
    if not out and not owner:          # v15: a refusal always says why (C25.4)
        why = NO_CLAIM_CUT if anchors_total else NO_CLAIM_PLACE.format(n=placed) if placed else NO_CLAIM
    return {"edits": out, "why": why, "owner": list(dict.fromkeys(owner))}


def claim_removals(raw: str, title: str = "") -> tuple[list[dict], str]:
    """The claim clusters Tier A may remove on its own: (raw edits, why none). A page that needs the owner
    (claim_plan "owner") gets none here."""
    plan = claim_plan(raw, title)
    if plan["owner"]:
        return [], "the owner decides: " + "; ".join(plan["owner"])[:300]
    return plan["edits"], plan["why"]


def apply_edits(raw: str, edits: list[dict]) -> str:
    for ed in sorted(edits, key=lambda x: -x["start"]):
        raw = raw[:ed["start"]] + ed.get("replacement", "") + raw[ed["end"]:]
    return raw


# ---------------- summary ----------------

SUMMARY_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["summary"],
                  "properties": {"summary": {"type": "string"}}}
SUMMARY_SYSTEM = (
    "You write a 2-3 sentence answer-first summary of a web page, at most 55 words, placed at its top. Use only facts, "
    "numbers, names and wording stated in the page text provided. Never add a number, date, name, brand, product, "
    "price, comparison, superlative, recommendation or claim that is not in the page. No first person, no 'In this "
    "article', no marketing words. Answer the reader's question in the first sentence. Plain text in the page's "
    "language.")
CLAIM_WORDS = {"best", "worst", "top", "leading", "most", "least", "better", "worse", "greater", "fewer", "more", "less",
               "proven", "guaranteed", "guarantee", "clinically", "scientifically", "effective", "recommended",
               "approved", "certified", "cure", "cures", "prevent", "prevents", "treat", "treats", "heal", "heals",
               "only", "always", "never", "every", "all", "ultimate", "perfect", "ideal", "superior", "revolutionary",
               "breakthrough", "safe", "safest", "free", "instantly", "instant", "fastest", "cheapest", "easiest",
               "number", "#1", "unique", "exclusive", "official", "expert", "experts", "award", "winning"}
COMPARATIVE = re.compile(r"\b(?:\w{3,}est|\w+er(?= than)|higher|lower|faster|slower|cheaper|stronger|weaker|easier|"
                         r"harder|safer|healthier|bigger|smaller|longer|shorter|larger)\b", re.I)
FIRST_PERSON_ANY = re.compile(r"\b(?:I|I'm|I've|I'd|me|my|mine|we|we're|we've|our|ours|us)\b", re.I)
GLUE = {"to", "and", "or", "of", "in", "a", "an", "the", "per", "for", "on", "at", "by", "with", "from", "is", "are",
        "was", "were", "than", "times", "x"}
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
# a number with its unit: the pair must be on the page as it is ("12 dollars", "30%", "8 weeks"), not just the number
QUANTITY = re.compile(r"(\d+(?:[.,]\d+)*)\s*(%|(?:percent|dollars?|euros?|pounds?|usd|eur|gbp|cents?|days?|weeks?|months?|"
                      r"years?|hours?|hrs?|minutes?|mins?|seconds?|secs?|mg|mcg|g|grams?|kg|kilograms?|lbs?|oz|ounces?|"
                      r"calories|kcal|cal|miles?|mi|km|kilometers?|m|meters?|cm|mm|inches|inch|in|feet|foot|ft|steps|reps|"
                      r"sets|servings?|cups?|tbsp|tsp|ml|l|liters?|litres?|gallons?|watts?|w|mah|gb|tb|mb|psi|mph|x|times|"
                      r"users?|seats?|people|members?|pages?|posts?|words?|links?|visitors?|clicks?)\b)", re.I)
URLISH = re.compile(r"https?://\S+|\bwww\.\S+|\b[\w-]+\.(?:com|org|net|io|co|gov|edu|uk|de|fr)\b", re.I)
# ordinary words that start a sentence with a capital: never a name
STARTERS = {"it", "its", "the", "this", "that", "these", "those", "there", "they", "their", "a", "an", "each", "both",
            "for", "in", "on", "at", "to", "with", "by", "from", "after", "before", "when", "while", "as", "and", "but",
            "or", "so", "you", "your", "also", "here", "then", "once", "start", "use"}
CAPWORD = re.compile(r"[A-Za-z][\w'’&.+-]*")


def _plain(s: str) -> str:
    from .refresh import norm_text
    return norm_text(s)


# words a summary may use without the page using them: function words only (every content word must be on the page)
STOP = set("""a an the and or but nor so yet for of in on at to by with from into onto over under about above below
between through during before after since until upon off out up down as than then that this these those there here it
its it's they them their theirs he she his her him you your yours is are was were be been being am do does did done
have has had having can could will would shall should may might must also just very too each both any some such
own same other another which who whom whose what when where why how while if whether because although though one ones
own's s t not no""".split())
NUMBER_WORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
                "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
                "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
                "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100, "thousand": 1000,
                "million": 1000000, "dozen": 12, "zero": 0}
NUMBER_WORD = re.compile(r"\b(" + "|".join(NUMBER_WORDS) + r")\b", re.I)
NEGATION_ANY = re.compile(r"\b(?:not|no|never|none|nothing|nobody|nowhere|neither|nor|without|cannot)\b|n't\b", re.I)
CONTENT_WORD = re.compile(r"[a-z][a-z'-]*", re.I)


def _stem(w: str) -> str:
    """A crude lemma: lower case, no possessive, and one plural, -ing, -ed or -ly ending off (stems of 3 letters
    or more). Enough to match "traps" with "trap" and "covered" with "covers"; anything else must match as written."""
    w = w.lower().strip("'-")
    if w.endswith("'s"):
        w = w[:-2]
    for suf, rep in (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", ""), ("ly", "")):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            return w[:-len(suf)] + rep
    return w


def _stems(text: str) -> set[str]:
    out = set()
    for w in CONTENT_WORD.findall(text.lower()):
        out.add(w)
        out.add(_stem(w))
        for part in re.split(r"[-']", w):          # "zodiac-based" also counts as "zodiac" and "based"
            if part:
                out.add(part)
                out.add(_stem(part))
    return out


def _content(text: str) -> list[str]:
    """The content words of a sentence, in order (function words and number words out)."""
    return [w for w in CONTENT_WORD.findall(text.lower()) if w.strip("'-") not in STOP and w not in NUMBER_WORDS
            and len(w.strip("'-")) > 1]


def _new_facts(s: str, page_sents: list[str]) -> str:
    """The review's checks (2026-12-08): every content word on the page (lemmatised), number words as digits, each
    number on the page in one sentence with the word that goes with it, and no negation the page does not make about
    the same things. '' when none is broken."""
    page_all = " ".join(page_sents)
    stems = _stems(page_all)
    for w in _content(s):
        if w not in stems and _stem(w) not in stems and not all(
                (p in stems or _stem(p) in stems) for p in re.split(r"[-']", w) if p):
            return f"word {w!r} is not in the page"
    digits = NUMBER_WORD.sub(lambda m: str(NUMBER_WORDS[m.group(1).lower()]), s)
    page_stems = [_stems(p) for p in page_sents]
    for m in NUMBER.finditer(digits):
        num = m.group(0)
        if not re.search(rf"(?<![\d.,]){re.escape(num)}(?![\d])", page_all):
            return f"number {num} is not in the page" + (" (written as a word)" if num not in s else "")
        after = _content(digits[m.end():m.end() + 40])[:1]
        before = _content(digits[max(0, m.start() - 40):m.start()])[-1:]
        word = (after or before or [""])[0]
        if not word:
            continue
        ok = any(re.search(rf"(?<![\d.,]){re.escape(num)}(?![\d])", p) and (word in st or _stem(word) in st)
                 for p, st in zip(page_sents, page_stems))
        if not ok:
            return f"{num} with {word!r} is not stated together in the page"
    for a, z in sentences(s):
        sent = s[a:z]
        if not NEGATION_ANY.search(sent):
            continue
        mine = {_stem(w) for w in _content(sent)}
        if not any(NEGATION_ANY.search(p) and len(mine & {_stem(w) for w in _content(p)}) >= 2 for p in page_sents):
            return f"the negation in {sent[:60]!r} is not in the page"
    return ""


ALIGN_SHARE = 0.8                # of a summary sentence's content words, in the page span's own order
MODAL = re.compile(r"\b(?:must|should|never|always|only|if|unless)\b", re.I)
_NEG_TOKEN = re.compile(r"\b(?:not|no|never|none|nothing|nobody|nowhere|neither|nor|without|cannot)\b|n't\b", re.I)
_TOKEN = re.compile(r"\d+(?:[.,]\d+)*|[a-z][a-z'-]*|n't\b", re.I)


def _tokens(text: str) -> list[tuple[str, str]]:
    """The sentence as (kind, value): ("num", digits), ("neg", ""), ("word", stem) for content words; function words
    dropped. Number words read as digits."""
    out = []
    for m in _TOKEN.finditer(NUMBER_WORD.sub(lambda x: str(NUMBER_WORDS[x.group(1).lower()]), text)):
        t = m.group(0)
        low = t.lower().replace("’", "'")
        if t[0].isdigit():
            out.append(("num", t))
        elif _NEG_TOKEN.fullmatch(low) or low.endswith("n't"):     # "don't", "cannot": the negation is what counts
            out.append(("neg", ""))
        else:
            for part in low.split("-"):                            # "zodiac-based" reads as "zodiac" "based"
                part = part.strip("'")
                if part and part not in STOP and len(part) > 1:
                    out.append(("word", _stem(part)))
    return out


def _lcs(a: list[str], b: list[str]) -> int:
    if not a or not b:
        return 0
    prev = [0] * (len(b) + 1)
    for x in a:
        cur = [0]
        for j, y in enumerate(b):
            cur.append(prev[j] + 1 if x == y else max(prev[j + 1], cur[j]))
        prev = cur
    return prev[-1]


def _neighbours(toks: list[tuple[str, str]], i: int) -> tuple[str, str]:
    """The content words right before and after token i ('' at the sentence's edge)."""
    before = next((v for k, v in reversed(toks[:i]) if k == "word"), "")
    after = next((v for k, v in toks[i + 1:] if k == "word"), "")
    return before, after


def _negated(toks: list[tuple[str, str]]) -> list[str]:
    """What each negation of a sentence bears on: the next content word (else the one before)."""
    out = []
    for i, (k, _) in enumerate(toks):
        if k == "neg":
            before, after = _neighbours(toks, i)
            out.append(after or before)
    return out


def _span_problem(sent: str, span: str, title_stems: set[str]) -> str:
    """Why the summary sentence does not say what this page span says ('' when it does)."""
    st, pt = _tokens(sent), _tokens(span)
    words = [v for k, v in st if k == "word"]
    page_words = [v for k, v in pt if k == "word"]
    have = set(page_words)
    # every content word in the span (the page's title words may frame the sentence)
    stray = [w for w in words if w not in have and w not in title_stems]
    if stray:
        return f"{stray[0]!r} is not in the page sentence it restates"
    core = [w for w in words if w in have]
    if not core:
        return "no page sentence says this"
    if _lcs(core, page_words) < ALIGN_SHARE * len(core):
        return "its words are in another order than the page's (who does what to whom may have changed)"
    # every number with the same content words on both sides, and a word the page binds to a number only with it
    for i, (k, v) in enumerate(st):
        if k != "num":
            continue
        nb = _neighbours(st, i)
        spots = [_neighbours(pt, j) for j, (kk, vv) in enumerate(pt) if kk == "num" and vv == v]
        if not spots:
            return f"number {v} is not in the page sentence it restates"
        if not any((not nb[0] or nb[0] == b) and (not nb[1] or nb[1] == a) for b, a in spots):
            return f"number {v} sits beside other words than in the page ({' '.join(x for x in nb if x)!r})"
    mine = {v for k, v in st if k == "num"}
    for j, (k, v) in enumerate(pt):
        if k == "num":
            unit = _neighbours(pt, j)[1]
            if unit and unit in words and v not in mine:
                return f"{unit!r} goes with {v} in the page"
    # negation: each one bears on the same word in both
    sn, pn = _negated(st), _negated(pt)
    for w in sn:
        if w not in pn:
            return f"a negation the page does not make ({w!r})"
    for w in pn:
        if w and w in words and w not in sn:
            return f"the page negates {w!r} and the summary does not"
    for m in MODAL.finditer(sent):
        if not re.search(rf"\b{m.group(0)}\b", span, re.I):
            return f"{m.group(0).lower()!r} is not in the page sentence it restates"
    for w in re.findall(r"[\w#'-]+", sent.lower()):
        if (w in CLAIM_WORDS or COMPARATIVE.fullmatch(w)) and not re.search(rf"(?<![\w-]){re.escape(w)}(?![\w-])", span, re.I):
            return f"{w!r} is not in the page sentence it restates"
    return ""


def _aligned(s: str, page_sents: list[str], title: str) -> str:
    """Every summary sentence restates ONE page sentence, or two adjacent ones (_span_problem): '' when it does,
    else the problem with the closest span."""
    title_stems = {v for k, v in _tokens(title) if k == "word"}
    spans = page_sents + [f"{a} {b}" for a, b in zip(page_sents, page_sents[1:])]
    span_sets = [{v for k, v in _tokens(x) if k == "word"} for x in spans]
    for a, z in sentences(s):
        sent = s[a:z]
        words = {v for k, v in _tokens(sent) if k == "word"}
        if not words:
            return f"no page sentence says this (in {sent[:60]!r})"
        need = words - title_stems
        fits = [i for i in range(len(spans)) if need <= span_sets[i] and words & span_sets[i]]
        if not any(not _span_problem(sent, spans[i], title_stems) for i in fits):
            closest = fits[0] if fits else max(range(len(spans)), key=lambda i: len(words & span_sets[i]), default=None)
            why = _span_problem(sent, spans[closest], title_stems) if closest is not None else ""
            return f"{why or 'no page sentence says this'} (in {sent[:60]!r})"
    return ""


def grounding_problem(summary: str, page: str, title: str = "", min_sentences: int = 2) -> str:
    """Why the summary may not go on the page ('' when it may): 2-3 sentences, at most SUMMARY_MAX_WORDS words, every
    number, quantity, date, proper noun, brand and URL in the page's own text (or its title), no comparative,
    superlative or claim word the page does not use, no first person, no markup; and every sentence restates one page
    sentence or two adjacent ones (_aligned, review 2026-12-08): its content words all there (the title's may frame
    it), at least ALIGN_SHARE of them in the page's order, each number between the same words, a word the page binds
    to a number only with that number, the same negations bearing on the same words, and must/should/never/always/
    only/if/unless, comparatives and claim words only when that span has them."""
    s = _plain(summary)
    if not s:
        return "empty"
    if "<" in s or ">" in s:
        return "markup in the summary"
    words = s.split()
    if len(words) > SUMMARY_MAX_WORDS:
        return f"{len(words)} words (at most {SUMMARY_MAX_WORDS})"
    n = len(sentences(s))
    if not min_sentences <= n <= 3:
        return f"{n} sentences ({min_sentences}-3)"
    if re.search(r"\bin this (?:article|guide|post|page)\b", s, re.I):
        return "filler ('in this article')"
    if FIRST_PERSON_ANY.search(s):
        return f"first person ({FIRST_PERSON_ANY.search(s).group(0)!r})"
    hay = _plain(f"{title}\n{page}")
    problem = fact_problem(s, hay)
    if problem:
        return problem
    page_sents = [hay[a:z] for a, z in sentences(hay)] or [hay]
    return _new_facts(s, page_sents) or _aligned(s, [_plain(page)[a:z] for a, z in sentences(_plain(page))] or [_plain(page)],
                                                 _plain(title))


def fact_problem(s: str, hay: str) -> str:
    """grounding_problem's fact checks of text `s` against the page text `hay` (its title and text): every address,
    number, quantity (number with its unit), proper noun and brand on the page, and no comparative, superlative or
    claim word the page does not use. '' when none is broken (seo_auto uses it too)."""
    low = hay.lower()
    page_words = set(re.findall(r"[\w'#+-]+", low))
    for u in URLISH.findall(s):
        if u.lower().rstrip(".,;:)") not in low:
            return f"address {u!r} is not in the page"
    for m in NUMBER.finditer(s):
        if not re.search(rf"(?<![\d.,]){re.escape(m.group(0))}(?![\d])", hay):
            return f"number {m.group(0)} is not in the page"
    for m in QUANTITY.finditer(s):
        num, unit = m.group(1), m.group(2)
        if unit.lower() in GLUE:
            continue
        pat = rf"(?<![\d.,]){re.escape(num)}[\s-]*{re.escape(unit)}" + (r"\b" if unit[-1:].isalnum() else "")
        if not re.search(pat, hay, re.I) and not (unit.lower() == "percent" and re.search(rf"(?<![\d.,]){re.escape(num)}\s*%", hay)) \
                and not (unit == "%" and re.search(rf"(?<![\d.,]){re.escape(num)}\s*percent", hay, re.I)):
            return f"quantity {m.group(0)!r} is not in the page"
    starts = {a for a, _ in sentences(s)}
    for m in CAPWORD.finditer(s):
        w = m.group(0).rstrip(".'’")
        if not w or not (w[0].isupper() or any(c.isupper() for c in w[1:]) or any(c.isdigit() for c in w)):
            continue
        if m.start() in starts and not any(c.isupper() for c in w[1:]) and not any(c.isdigit() for c in w):
            if w.lower() not in page_words and w.lower() not in STARTERS:
                return f"{w!r} is not in the page"
            continue
        if not re.search(rf"(?<![\w]){re.escape(w)}(?![\w])", hay):
            return f"name {w!r} is not in the page"
    for w in re.findall(r"[\w#'-]+", s.lower()):
        if (w in CLAIM_WORDS or COMPARATIVE.fullmatch(w)) and w not in page_words:
            return f"claim word {w!r} is not in the page"
    if re.search(r"\b\w+er than\b", s, re.I):
        for m in re.finditer(r"\b(\w+er) than\b", s, re.I):
            if m.group(1).lower() not in page_words:
                return f"comparison {m.group(0)!r} is not in the page"
    return ""


ANSWERED_TOP = re.compile(r"quick answer|short answer|tl;?\s?dr|in short\b|in a nutshell|key takeaways?|bottom line|"
                          r"at a glance|summary\b|the short version", re.I)


def opens_with_answer(raw: str, question: str) -> bool:
    """True when the post already starts with an answer: an engine box (quick answer or summary), a labelled short
    answer in its first 3,000 characters, or a first 70 words that answer the question (score.answers_first)."""
    from . import refresh as R
    from .fixer import ANSWER_MARK
    if SUMMARY_MARK in raw or ANSWER_MARK in raw:
        return True
    text = R.visible(raw)[0]
    if ANSWERED_TOP.search(text[:3000]):
        return True
    try:
        from ..score import answers_first
        return bool(answers_first(text, question or "")[0])
    except Exception:
        return False


def draft_summary(ctx: Ctx, url: str, title: str, question: str, page: str) -> tuple[str, str, dict | None]:
    """(summary, problem, drafted_by): a grounded summary, or '' with why not. Without a provider: ('', 'no drafting
    provider', None), nothing called."""
    if not getattr(ctx.drafter, "available", False):
        return "", "no drafting provider", None
    out = ctx.drafter.json(SUMMARY_SYSTEM, f"Page: {url}\nTitle: {title}\nQuestion readers ask: {question or title}\n\n"
                                           f"Page text:\n{page[:9000]}\n\nWrite the summary.", SUMMARY_SCHEMA,
                           max_tokens=1500, tier="standard")
    from ..llm import drafted_by
    by = drafted_by(ctx.drafter) if out else None
    text = " ".join(str((out or {}).get("summary") or "").split())
    if not text:
        return "", "no draft", by
    problem = grounding_problem(text, page, title)
    return ("" if problem else text), problem, by


# ---------------- extractive quick answer (no AI provider: owner decision 2026-12-09) ----------------

QUICK_MAX_WORDS = SUMMARY_MAX_WORDS     # the quick answer: 1-2 consecutive page sentences, at most this many words
QUICK_SENT_WORDS = (6, 45)              # words in one sentence of it
QUICK_TRIES = 12                        # posts read for a quick answer per site per run, at most
# a title or H1 that asks a question, or names one by its shape ("X vs Y", "how to", "meaning", "causes", ...)
ASKS = re.compile(r"\?|^\s*(?:how|what|why|when|where|which|who|whose|can|could|should|would|will|is|are|was|were|do|does|"
                  r"did|has|have)\b|\b(?:how to|how much|how long|how often|how many|vs\.?|versus|difference|meaning|means|"
                  r"explained|definition|guide|step[- ]by[- ]step|ways to|tips|reasons?|causes?|signs|symptoms|benefits|"
                  r"cost|price|worth it|types of|best|care|troubleshoot\w*|fix(?:es|ing)?|problems?|ideas|what is|"
                  r"why do|need to know)\b", re.I)
QUICK_GENERIC = {"guide", "complete", "ultimate", "everything", "know", "need", "tips", "ways", "best", "top", "easy",
                 "simple", "beginners", "beginner", "step", "steps", "explained", "full", "quick", "detailed", "smart",
                 "expert", "proven", "essential", "update", "updated", "new", "help", "helpful", "plus", "faq", "faqs", "vs", "versus",
                 "2023", "2024", "2025", "2026", "2027"}
# what a quick answer never copies: a question, the author (first person), a negated or myth claim, a disclaimer or
# affiliate note, an author bio, an aside about the page itself, a sentence that points back to one before it
QUICK_MYTH = re.compile(r"\bmyths?\b|misconception|contrary to|people (?:often )?(?:think|believe|assume)|commonly (?:thought|believed)|"
                        r"it'?s a common belief|rumou?r", re.I)
QUICK_DISCLAIMER = re.compile(r"disclaim|affiliate|commission|as an amazon associate|sponsored|we may earn|may earn|"
                              r"(?:medical|legal|financial|professional) advice|consult (?:a|an|your)|for informational purposes|"
                              r"this (?:post|article|page) (?:may )?contains?|paid link|partner link|privacy policy|terms of", re.I)
QUICK_BIO = re.compile(r"about the author|(?:is|am) a (?:writer|blogger|editor|author|founder|journalist|freelance)|"
                       r"years of experience|holds? a (?:degree|certificat)|has written|writes about|lives in", re.I)
# a sentence that praises the topic or instructs the reader answers nothing (measured 2026-12-09 on the live posts:
# "Understanding the basics of X is essential for anyone looking to delve...", "Describe a magical kingdom...")
QUICK_FILLER = re.compile(
    r"^(?:understanding|knowing|learning|mastering|exploring)\b[^.]*\b(?:is|are)\s+(?:essential|important|key|crucial|"
    r"vital|the (?:first|key) step)|^(?:describe|write|imagine|create|compose|generate|draft|pretend)\b|"
    r"\bstatement piece\b|\bsure to\b|\blook no further\b|\bcongratulations\b|\bin today'?s\b|\bdelve\b|\bunravel",
    re.I)
QUICK_ASIDE = re.compile(r"\bin this (?:article|guide|post|page|blog|review|piece)\b|\bthis (?:article|guide|post|page)\b|"
                         r"\bread on\b|keep reading|\blet'?s\b|\blet us\b|\bbelow\b|\babove\b|the following|\bclick\b|check out|"
                         r"\bscroll\b|table of contents|stay tuned|you'?ll (?:learn|find|discover)|we'?ll|\bsee (?:our|the) "
                         r"|\bfor more\b|\blearn more\b|\bsubscribe\b|\bnewsletter\b|\bdownload\b|\bbuy\b|\bshop\b|"
                         r"\bdeal\b|\bdiscount\b|\bcoupon\b|\bprice(?:s|d)?\b|\$\d", re.I)
QUICK_BACKREF = re.compile(r"^(?:this|that|these|those|it|it's|its|they|their|them|he|she|his|her|here|there|so|but|and|or|"
                           r"also|however|then|thus|therefore|plus|additionally|moreover|furthermore|yet|still|instead|"
                           r"otherwise|such|both|another|other|similarly|likewise|again|as a result|in addition|for example|"
                           r"for instance|in fact|of course|first|second|third|finally|next|lastly|meanwhile|now|well|yes|no|"
                           r"ok|okay|oh|sure|which|whose|whereas|while|although|though|because|since|unless|if|when|once|"
                           r"after|before)\b", re.I)
# a section whose heading only announces the answer ("Quick answer", "Short answer", "TL;DR", "In short")
QUICK_ANSWER_HEAD = re.compile(r"^\W*(?:the\s+)?(?:quick|short|direct|simple|brief)\s+answer\b|^\W*tl;?\s*dr\b|^\W*in short\b|"
                               r"^\W*(?:the\s+)?bottom line\b|^\W*at a glance\b|^\W*(?:summary|overview)\W*$", re.I)
QUICK_SECTION_SKIP = re.compile(r"myth|misconception|disclaim|disclosure|about (?:the )?author|about us|\bbio\b|references|"
                                r"sources|citations|related (?:posts|articles|reading)|further reading|comments|"
                                r"product|reviews?\b|pros\b|cons\b|verdict|price|deal", re.I)


def _qterms(text: str) -> set[str]:
    """The content words of a title, H1 or query, lemmatised, without words that only frame it ("guide", "best")."""
    return {_stem(w) for w in _content(text) if w not in QUICK_GENERIC and _stem(w) not in QUICK_GENERIC}


def asks_question(title: str, h1: str = "", question: str = "") -> bool:
    """The title or H1 asks a question or implies one by its shape; or the audit's question for the page is a search
    query other than the title (the question its lead should answer)."""
    if ASKS.search(title or "") or ASKS.search(h1 or ""):
        return True
    q = " ".join(str(question or "").split()).lower()
    return bool(q) and q not in (str(title or "").lower(), str(h1 or "").lower()) and len(_qterms(q)) >= 2


def _sentence_ok(sent: str, raw_span: str, first: bool) -> str:
    """Why this page sentence may not be (part of) a quick answer ('' when it may)."""
    n = len(sent.split())
    if not QUICK_SENT_WORDS[0] <= n <= QUICK_SENT_WORDS[1]:
        return "length"
    if sent.rstrip().endswith("?") or sent.rstrip().endswith(":") or not sent.rstrip()[-1:] in ".!":
        return "question or not a full sentence"
    if FIRST_PERSON_ANY.search(sent):
        return "first person"
    if NEGATION_ANY.search(sent) or QUICK_MYTH.search(sent):
        return "negated or myth claim"
    if QUICK_DISCLAIMER.search(sent) or disclosure(sent):
        return "disclaimer"
    if QUICK_BIO.search(sent):
        return "bio"
    if QUICK_FILLER.search(sent.strip()):
        return "filler or an instruction, not an answer"
    if QUICK_ASIDE.search(sent) or URLISH.search(sent) or any(q in sent for q in QUOTE_CHARS):
        return "aside, address or quotation"
    if first and QUICK_BACKREF.search(sent.strip()):
        return "points back to a sentence before it"
    from .refresh import TAGS
    if "[" in raw_span or any(m.group(2).lower() not in INLINE_OK for m in TAGS.finditer(raw_span)):
        return "link or markup"
    return ""


def quick_answer(raw: str, title: str, question: str = "", queries=(), h1: str = "") -> tuple[str, str, dict]:
    """(text, why not, info): the extractive quick answer for a post (owner decision 2026-12-09: no AI provider). 1-2
    consecutive sentences copied verbatim from one paragraph of the page's own running text (Tier A's _paragraphs:
    no callout, box, quote, list, table, image, affiliate link, shortcode or results section; never in a section about
    myths, disclaimers, the author, products, prices or sources) that best answer the title: the most content words
    shared with the title/H1 and the audit's question (at least half, and 2 when there are 2 or more), then the page's
    top Search Console queries, then an early place (the intro, or the start of a section whose heading shares the
    title's words). Each sentence is a full statement of 6-45 words, at most QUICK_MAX_WORDS together, with no first
    person, question, negation, myth, disclaimer, bio, aside about the page, address, quotation, link or markup, and the
    first never points back to a sentence before it, and it stands early (the intro, or the start of a section that asks
    the title's question or announces the answer) unless it carries every word of the question. The page's very first
    sentence is no quick answer: it opens the page already. Because the text is copied, grounding_problem passes against
    the paragraph it came from (checked here: a failure is a bug and the page is skipped). info: {"paragraph", "section", "score", "overlap", "tested"}."""
    from . import refresh as R
    from .fixer import mask
    info: dict = {"tested": 0}
    if not asks_question(title, h1, question):
        return "", "the title asks no question", info
    want = _qterms(f"{title} {h1}") | _qterms(question)
    tq = _qterms(question) or _qterms(title)
    if not tq:
        return "", "the title has no content words to answer", info
    query_terms = [t for t in (_qterms(q) for q in queries or ()) if len(t) >= 2][:5]
    masked = mask(raw)
    tree = R.blocks(raw)
    heads = [(m.start(), R.visible(raw, m.start(), m.end(), masked)[0].strip(), int(m.group(1)))
             for m in R.HEADING.finditer(masked)]
    h1_at = next((at for at, _, lvl in heads if lvl == 1), -1)
    paras = [p for p in _paragraphs(raw, masked, tree, [(at, t) for at, t, _ in heads]) if p["s"] > h1_at]
    if not paras:
        return "", "no paragraph of running text", info
    words_before = 0
    best = None
    seen_in_section: dict[int, int] = {}
    for i, p in enumerate(paras):
        above = [(at, t) for at, t, lvl in heads if at < p["s"] and lvl > 1]
        sec_at, sec = above[-1] if above else (-1, "")
        nth = seen_in_section.get(sec_at, 0)
        seen_in_section[sec_at] = nth + 1
        start_words = words_before
        words_before += len(p["text"].split())
        if not p["eligible"] or (sec and QUICK_SECTION_SKIP.search(sec)):
            continue
        # a section that asks the title's question: it shares the title's words and adds none of its own
        # ("Philodendron Red Emerald Humidity Needs" is about humidity and "Decorating with Philodendron Fuzzy Petiole"
        # about decorating, not the care guide the title promises: both were picked on the live posts at "one extra")
        sec_terms = _qterms(sec)
        sec_match = bool(QUICK_ANSWER_HEAD.search(sec)) or (
            len(sec_terms & tq) >= min(2, len(tq)) and not sec_terms - want)
        early = (not sec and nth < 3) or (sec_match and nth < 2)
        sents = [(a, z, p["text"][a:z].strip()) for a, z in p["sents"]]
        offs = [len(p["text"][:a].split()) for a, _ in p["sents"]]
        for k, (a, z, sent) in enumerate(sents):
            info["tested"] += 1
            raw_span = raw[p["pos"][a]:_raw_end(raw, p["pos"][z - 1])] if z > a else ""
            if _sentence_ok(sent, raw_span, True):
                continue
            if start_words + offs[k] == 0:      # the page's first sentence: it opens the page already
                continue
            blocks = [([sent], z)]
            if k + 1 < len(sents):
                a2, z2, nxt = sents[k + 1]
                span2 = raw[p["pos"][a2]:_raw_end(raw, p["pos"][z2 - 1])] if z2 > a2 else ""
                if not _sentence_ok(nxt, span2, False) and len(sent.split()) + len(nxt.split()) <= QUICK_MAX_WORDS:
                    blocks.append(([sent, nxt], z2))
            for blk, blk_end in blocks:
                text = " ".join(blk)
                have = _stems(text)
                hit = {t for t in tq if t in have}
                if len(hit) < (2 if len(tq) >= 2 else 1) or len(hit) * 2 < len(tq):
                    continue
                # where it stands: early (the intro, or the start of a section that asks the title's question), or it
                # carries every word of the question; a fact from deep in a side section answers a different question
                if not early and len(hit) < len(tq):
                    continue
                extra = len({t for t in want if t in have} - hit)
                qfit = max((len(t & have) / len(t) for t in query_terms), default=0.0)
                # a second sentence only when it adds a title or query word the first lacks
                if len(blk) == 2 and not (({t for t in want if t in _stems(blk[1])} - _stems(blk[0]))
                                          or any((t & _stems(blk[1])) - _stems(blk[0]) for t in query_terms)):
                    continue
                score = (2.0 * len(hit) / len(tq) + 0.25 * extra + qfit + (0.6 if early else 0.0) + (0.3 if sec_match else 0.0)
                         + 0.4 / (1 + i) - (0.1 if len(blk) == 2 else 0.0))
                if best is None or score > best[0]:
                    # the page's own characters (curly quotes, dashes, entities), not the normalized text
                    own = raw[p["pos"][a]:_raw_end(raw, p["pos"][blk_end - 1])]
                    best = (score, text, p["text"], own, {"paragraph": i, "section": sec[:120], "score": round(score, 2),
                                          "overlap": f"{len(hit)}/{len(tq)}", "sentences": len(blk)})
    if best is None:
        return "", "no sentence of the page's own prose answers the title", info
    _, text, para, own, where = best
    info.update(where)
    # copied text always passes: checked against the paragraph it was copied from (the page's own text there; the whole
    # page's text runs a heading into the sentence after it). A failure here is a bug, and nothing is written.
    problem = "" if text in para else "not a verbatim copy of the paragraph"
    problem = problem or grounding_problem(text, para, title, min_sentences=1)
    if problem:
        return "", f"grounding check failed on copied text: {problem}", info
    # what goes on the page is the same words in the page's own typography; it normalizes back to the checked text
    own = re.sub(r"\s+", " ", H.unescape(re.sub(r"<[^>]+>", "", own))).strip()
    return (own if R.norm_text(own) == text else text), "", info


def summary_html(text: str, gutenberg: bool) -> str:
    p = f'<p class="{SUMMARY_MARK}">{H.escape(text, quote=False)}</p>'
    return (f'<!-- wp:paragraph {{"className":"{SUMMARY_MARK}"}} -->\n{p}\n<!-- /wp:paragraph -->\n\n' if gutenberg
            else p + "\n\n")


def _open_elements(masked: str, pos: int) -> list[str]:
    """The elements still open at `pos` (any element, a plain div included; an unclosed <p> is closed by the next)."""
    from .refresh import TAGS, VOID
    stack: list[str] = []
    for m in TAGS.finditer(masked, 0, pos):
        closing, name, selfc = m.group(1), m.group(2).lower(), m.group(3)
        if name in VOID or selfc or name == "p":
            continue
        if closing:
            for i in range(len(stack) - 1, -1, -1):
                if stack[i] == name:
                    del stack[i:]
                    break
        else:
            stack.append(name)
    return stack


# page builders keep their layout in shortcodes or their own markup: no place in it is known to be safe
BUILDER = re.compile(r"\[(?:vc_|et_pb_|fusion_|cs_|av_|fl_builder|tatsu|themify|brizy|ct_|wpb_|mk_|us_|tdc_|tm_)|"
                     r"\belementor\b|\bfl-builder\b|\bet_pb_|\bbrxe-|\boxy-", re.I)


def place_summary(raw: str, text: str) -> tuple[str, str]:
    """(the content with the summary (class SUMMARY_MARK) at its top, '') or ('', why not): right after the
    content's first H1 when it has one (not inside a layout block), else at the very start. Never on a page whose
    content is laid out by a page builder ([vc_row], Divi, Elementor...) or that already has one."""
    from . import refresh as R
    from .fixer import mask
    if SUMMARY_MARK in raw:
        return "", "the page already has a summary"
    masked = mask(raw)
    if BUILDER.search(masked) or BUILDER.search(raw[:4000]):
        return "", "a page builder lays out this page: no safe place for a summary"
    html_ = summary_html(text, "<!-- wp:" in raw)
    m = re.search(r"<h1\b[^>]*>.*?</h1\s*>", masked, re.I | re.S)
    if not m:
        return html_ + raw, ""
    if _wrapped(raw, masked, m.start()) or _open_elements(masked, m.start()):
        return "", "the page's H1 sits inside a layout block: no safe place for a summary"
    at = m.end()
    b = R.block_at(R.blocks(raw), m.start())
    if b is not None:
        if b.name.removeprefix("core/") != "heading":
            return "", f"the page's H1 sits inside a {b.name} block: no safe place for a summary"
        at = b.end
    return raw[:at].rstrip() + "\n\n" + html_.rstrip("\n") + "\n\n" + raw[at:].lstrip(), ""


# ---------------- broken or contradictory sections (detection only) ----------------

UNITS = r"(?:oz|g|kg|lb|lbs|mm|cm|in|inches|ft|feet|hours?|hrs?|minutes?|mins?|mah|w|watts?|v|volts?|ml|l|liters?|litres?|gallons?|psi|mph|km/h|%)"
SPEC_VALUE = re.compile(rf"^\s*(\d+(?:[.,]\d+)?)\s*({UNITS})\s*$", re.I)


def section_findings(html_: str) -> list[dict]:
    """Detection only: [{"type": empty_section | duplicate_heading | contradiction, ...}] for one post's HTML. An empty
    section is a heading followed by a heading of the same or higher level with nothing between; a duplicate is the
    same heading text twice at one level; a contradiction is a two-cell table row "<label> | <number> <unit>" whose
    label a sentence of the text repeats with another number in the same unit (and not the table's)."""
    from . import refresh as R
    from .fixer import mask
    masked = mask(html_ or "")
    heads = [(int(m.group(1)), R.visible(html_, m.start(), m.end(), masked)[0].strip(), m.start(), m.end())
             for m in R.HEADING.finditer(masked) if m.group(1) in "234"]
    out: list[dict] = []
    for i, (lvl, text, _, end) in enumerate(heads):
        nxt = heads[i + 1] if i + 1 < len(heads) else None
        if nxt and nxt[0] <= lvl:
            between = html_[end:nxt[2]]
            if not R.visible(between, first=True)[0].strip() and not re.search(r"<(img|table|ul|ol|iframe|figure|video)\b", between, re.I):
                out.append({"type": "empty_section", "heading": text[:160]})
    seen: dict[tuple, int] = {}
    for lvl, text, _, _ in heads:
        k = (lvl, text.lower())
        seen[k] = seen.get(k, 0) + 1
    out += [{"type": "duplicate_heading", "heading": t[:160], "count": n} for (_, t), n in seen.items() if n > 1 and t]
    specs = []
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr\s*>", html_ or "", re.S | re.I):
        cells = [R.norm_text(re.sub(r"<[^>]+>", " ", c)) for c in re.findall(r"<t[hd]\b[^>]*>(.*?)</t[hd]\s*>", row, re.S | re.I)]
        if len(cells) == 2 and 1 <= len(cells[0].split()) <= 4 and (m := SPEC_VALUE.match(cells[1])):
            specs.append((cells[0], m.group(1).replace(",", "."), m.group(2).lower()))
    if specs:
        text = " ".join(R.norm_text(re.sub(r"<[^>]+>", " ", p)) for p in re.findall(r"<p\b[^>]*>(.*?)</p\s*>", html_ or "", re.S | re.I))
        spans = sentences(text)
        for label, value, unit in specs[:20]:
            for a, z in spans:
                sent = text[a:z]
                if not re.search(rf"\b{re.escape(label)}\b", sent, re.I):
                    continue
                nums = [n.replace(",", ".") for n, u in re.findall(rf"(\d+(?:[.,]\d+)?)\s*({UNITS})\b", sent, re.I) if u.lower() == unit]
                if nums and value not in nums:
                    out.append({"type": "contradiction", "label": label[:80], "table": f"{value} {unit}",
                                "text": sent[:240], "found": ", ".join(f"{n} {unit}" for n in nums[:3])})
                    break
    return out[:6]


# ---------------- records ----------------

def _fixes_path(domain: str):
    return store.data("fixes", f"{domain}.json")


def history(domain: str) -> list[dict]:
    rows = store.read_json(_fixes_path(domain), []) or []
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


def _put(domain: str, rec: dict) -> None:
    """Write one record (replacing the one with its id), at once: a crash later never loses it."""
    rows = store.read_json(_fixes_path(domain), []) or []
    rows = rows if isinstance(rows, list) else []
    for i, r in enumerate(rows):
        if isinstance(r, dict) and r.get("id") == rec["id"] and r.get("fix") == rec.get("fix"):
            rows[i] = rec
            break
    else:
        rows.append(rec)
    store.write_json(_fixes_path(domain), rows)


def _sha(text: str) -> str:
    return hashlib.sha1((text or "").encode("utf-8")).hexdigest()


def _same(a: str, b: str) -> bool:
    """WordPress may change line endings and spaces when it saves; nothing else counts as the same content."""
    return " ".join((a or "").split()) == " ".join((b or "").split())


def attempts_today(rows: list[dict], day: date) -> int:
    return sum(1 for r in rows if r.get("fix") == KIND and str(r.get("date")) == str(day) and r.get("result") in ATTEMPTS)


def daily_cap(cfg) -> int:
    raw = getattr(cfg, "raw", None) or {}
    v = (raw.get("content_tier_a") or {}).get("daily_cap", DAILY_CAP) if isinstance(raw.get("content_tier_a"), dict) else DAILY_CAP
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else DAILY_CAP


def enabled(ctx: Ctx, site: Site) -> bool:
    try:
        return bool(site.wordpress) and KIND in ctx.cfg.fixes_for(site)
    except Exception:
        return False


# ---------------- selection ----------------

def _summaries_path(domain: str):
    return store.data("tier_a", f"{domain}-summaries.json")


def summary_failures(domain: str, day: date) -> set[str]:
    """Pages (norm_url) whose summary attempt failed within SUMMARY_RETRY_DAYS: no AI call is spent on them again."""
    since = str(day - timedelta(days=SUMMARY_RETRY_DAYS))
    d = store.read_json(_summaries_path(domain), {}) or {}
    return {k for k, v in (d.items() if isinstance(d, dict) else []) if isinstance(v, dict) and str(v.get("date", "")) >= since}


def note_summary_failure(domain: str, url: str, day: date, problem: str) -> None:
    d = store.read_json(_summaries_path(domain), {}) or {}
    d = d if isinstance(d, dict) else {}
    since = str(day - timedelta(days=SUMMARY_RETRY_DAYS))
    d = {k: v for k, v in d.items() if isinstance(v, dict) and str(v.get("date", "")) >= since}
    d[norm_url(url)] = {"date": str(day), "url": url, "problem": str(problem)[:200]}
    store.write_json(_summaries_path(domain), d)


def _no_claims_path(domain: str):
    return store.data("tier_a", f"{domain}-no-claims.json")


def no_claim_memory(domain: str, day: date) -> dict[str, dict]:
    """norm_url -> {"date", "url", "modified", "hash", "why", "rules"}: posts read for claims within NO_CLAIM_DAYS that
    had none Tier A may remove, under today's CLAIM_RULES."""
    since = str(day - timedelta(days=NO_CLAIM_DAYS))
    d = store.read_json(_no_claims_path(domain), {}) or {}
    return {k: v for k, v in (d.items() if isinstance(d, dict) else []) if isinstance(v, dict)
            and str(v.get("date", "")) >= since and v.get("rules") == CLAIM_RULES}


def remember_no_claim(domain: str, url: str, post: dict, why: str, day: date) -> None:
    """Remember that this version of the post (its modified date and the hash of its raw content, as the corpus cache
    computes it) has no claim Tier A may remove: candidates() leaves it out until either changes."""
    from ..corpus import content_hash
    d = no_claim_memory(domain, day)
    d[norm_url(url)] = {"date": str(day), "url": url, "modified": str(post.get("modified") or ""),
                        "hash": content_hash(post.get("raw") or ""), "why": str(why)[:200], "rules": CLAIM_RULES}
    store.write_json(_no_claims_path(domain), d)


def current_versions(domain: str, day: date | None = None, posts: list[dict] | None = None) -> dict[str, dict]:
    """norm_url -> {"modified", "hash"} of the posts whose current version is known this run (v15 review, C25.4):
    first the content scan's WordPress listing of this run (`posts`, {url, modified}: the modified date only), then
    the corpus cache (aeo/corpus.py) only when it was synced on `day` (the fixer syncs it only on days with a link or
    redirect job; an older cache would hide an owner edit). {} otherwise: then nothing is known to be unchanged and
    every remembered post is read again."""
    from .. import corpus
    out: dict[str, dict] = {}
    doc = corpus.load(domain) or {}
    if day is not None and str(doc.get("synced") or "")[:10] >= str(day):
        for e in (doc.get("posts") or {}).values():
            if isinstance(e, dict) and e.get("link"):
                out[norm_url(str(e["link"]))] = {"modified": str(e.get("modified") or ""), "hash": str(e.get("hash") or "")}
    for p in posts or []:
        if isinstance(p, dict) and p.get("url") and p.get("modified"):
            k = norm_url(str(p["url"]))
            cached = out.get(k) or {}
            # the listing is this run's word on the modified date; the cache's hash counts only for the same version
            out[k] = {"modified": str(p["modified"]),
                      "hash": cached.get("hash", "") if cached.get("modified") == str(p["modified"]) else ""}
    return out


def _unchanged(mem: dict, cur: dict | None) -> bool:
    return bool(cur) and bool(mem.get("modified")) and mem.get("modified") == cur.get("modified") \
        and (not mem.get("hash") or not cur.get("hash") or mem["hash"] == cur["hash"])


def _audit(domain: str) -> dict:
    d = store.read_json(store.data("audit", f"{domain}.json"), {}) or {}
    return d if isinstance(d, dict) else {}


def _issue_codes(row: dict) -> set[str]:
    return {(i.get("code") if isinstance(i, dict) else str(i)) for i in row.get("issues") or []}


def candidates(site: Site, day: date, stats: dict | None = None, posts: list[dict] | None = None) -> list[dict]:
    """Pages to look at today, in order: pages with first-person money claims on record (aeo.quality content
    findings), then pages whose opening does not answer their question (audit issue no_direct_answer), most Search
    Console impressions first. Left out: pages the refresh drafting leaves alone (refresh._busy: an open refresh, one
    published, failed or stale lately, one the owner rejected lately), a Tier A edit on the post within REEDIT_DAYS, or
    a Tier A edit the owner undid (never again), the homepage and anything not a 200 article. A page whose summary
    failed its checks within SUMMARY_RETRY_DAYS gets no new summary attempt. A post read for claims within NO_CLAIM_DAYS
    that had none to remove is no claim candidate while this run's WordPress listing (`posts`) or a corpus cache synced
    today shows the same modified date (and content) (v15; `stats["claims_remembered"]` counts them)."""
    from .. import quality
    from . import refresh as R
    from .seo_auto import noindexed
    busy = R._busy(R.load(site.domain), day, rejected=True)
    since = str(day - timedelta(days=REEDIT_DAYS))
    recent, undone = set(), set()
    for r in history(site.domain):
        if r.get("fix") == KIND and r.get("url"):
            if r.get("undone") or r.get("result") in ("reverted", "revert_failed"):
                undone.add(norm_url(r["url"]))
            # only an edit that is (or may be) on the post holds the page: an error with nothing changed does not
            if str(r.get("date") or "") >= since and r.get("result") in DONE + ("saving",):
                recent.add(norm_url(r["url"]))
    no_summary = summary_failures(site.domain, day)
    open_refresh = busy
    audit = {norm_url(r["url"]): r for r in _audit(site.domain).values() if isinstance(r, dict) and r.get("url")}
    out: dict[str, dict] = {}

    def usable(url: str) -> bool:
        k = norm_url(url)
        row = audit.get(k) or {}
        return (site.owns(url) and k not in open_refresh and k not in recent and k not in undone
                and row.get("kind", "article") == "article" and row.get("status", 200) == 200 and not noindexed(row))

    memory = no_claim_memory(site.domain, day)
    versions = current_versions(site.domain, day, posts) if memory else {}
    remembered = 0
    for p in quality.refresh_targets(site.domain):
        if p.get("claims") and usable(p["url"]):
            k = norm_url(p["url"])
            if k in memory and _unchanged(memory[k], versions.get(k)):
                remembered += 1          # read before, nothing to remove, the post unchanged since: not read again
                continue
            out[k] = {"url": p["url"], "title": p.get("title", ""), "claims": len(p["claims"]), "summary": False}
    if stats is not None:
        stats["claims_remembered"] = remembered
    rows = sorted((r for r in audit.values() if "no_direct_answer" in _issue_codes(r) and usable(r["url"])),
                  key=lambda r: (-float(r.get("impressions") or 0), -float(r.get("clicks") or 0), r["url"]))
    for r in rows:
        k = norm_url(r["url"])
        if k in no_summary:
            continue
        if k in out:
            out[k]["summary"] = True
        else:
            out[k] = {"url": r["url"], "title": r.get("title", ""), "claims": 0, "summary": True}
    for k, c in out.items():
        row = audit.get(k) or {}
        c["question"] = row.get("question") or ""
        c["h1"] = row.get("h1") or ""
        c["ymyl"], c["ymyl_term"] = is_ymyl(c["title"], c["h1"], c["url"])
    return sorted(out.values(), key=lambda c: (-c["claims"], not c["summary"]))


# ---------------- the write ----------------

def _guard(raw: str, new: str) -> str:
    """Why the new content must not be saved ('' when it may): every image, link, affiliate link and shortcode kept,
    every non-paragraph block kept, at most MAX_SHRINK of the words gone."""
    from . import refresh as R
    from .fixer import SHORTCODE, mask
    if new == raw:
        return "nothing changed"
    lost = [s for s in set(R._srcs(raw)) if s not in R._srcs(new)]
    if lost:
        return f"images would be lost: {', '.join(sorted(lost)[:2])}"
    if set(R._hrefs(raw)) != set(R._hrefs(new)):
        return "links would change"
    if len(SHORTCODE.findall(mask(raw))) != len(SHORTCODE.findall(mask(new))):
        return "shortcodes would change"
    count = lambda s: sorted(m.group(2) for m in R.BLOCK.finditer(s) if m.group(2).removeprefix("core/") != "paragraph")
    if count(raw) != count(new):
        return "a block other than a paragraph would change"
    wb, wa = R._words(raw), R._words(new)
    if wa < wb * (1 - MAX_SHRINK):
        return f"the post would shrink from {wb} to {wa} words"
    return ""


def _look(url: str):
    """The live page past page caches: Googlebot's user agent, else a browser's. (fetched, how)"""
    from .fixer import busted
    live = fetch_as(busted(url), "Googlebot")
    if live.status == 200 and not is_challenge(live.status, live.headers, live.text):
        return live, "Googlebot"
    alt = fetch(busted(url))
    if alt.status == 200 and not is_challenge(alt.status, alt.headers, alt.text):
        return alt, "browser"
    return live, "Googlebot"


def _state(live) -> str:
    """ok | challenge | down."""
    if live.status == 200 and not is_challenge(live.status, live.headers, live.text):
        return "ok"
    if is_challenge(live.status, live.headers, live.text):
        return "challenge"
    return "down"


def _visible_changes(text: str, rec: dict) -> tuple[bool, int, int]:
    """(every change shows, changes, shown): removed sentences gone, the summary there."""
    from . import refresh as R
    t = R.norm_text(text)
    checks = [R.norm_text(s) not in t for e in rec["edits"] if e["type"] == "claim_removed" for s in e["sentences"]]
    checks += [R.norm_text(e["after"]) in t for e in rec["edits"] if e["type"] == "summary_added"]
    return all(checks) and bool(checks), len(checks), sum(checks)


def _undo_visible(text: str, rec: dict) -> bool:
    """The undo shows on the live page (v13): the removed sentences are back and the added summary is gone."""
    from . import refresh as R
    t = R.norm_text(text)
    checks = [R.norm_text(s) in t for e in rec.get("edits") or [] if e.get("type") == "claim_removed" for s in e.get("sentences") or []]
    checks += [R.norm_text(e["after"]) not in t for e in rec.get("edits") or [] if e.get("type") == "summary_added" and e.get("after")]
    return all(checks) and bool(checks)


def _restore(wp, post: dict, raw: str, keep: bool = False) -> tuple[bool, str]:
    """Put the backed-up content back and read it again: (restored, detail)."""
    try:
        with restoring():
            _save(wp, post, raw, keep)
        again = wp.get(post["kind"], post["id"])
    except Exception as exc:
        return False, f"restore failed ({type(exc).__name__}: {str(exc)[:120]})"
    if again is not None and _same(again["raw"], raw):
        return True, "restored from the backup"
    return False, "restore saved, but the post reads back different from the backup"


def _owner_restore_action(ctx: Ctx, site: Site, rec: dict) -> None:
    store.add_action(site.domain, f"Tier A edit {rec['id']} on {rec['url']} could not be undone automatically: restore "
                     f"the post from {rec.get('backup', 'its backup')} (WordPress → Revisions) and check the page",
                     "refresh", ctx.owner, key=f"tier-a-restore-{site.domain}-{rec.get('post_id')}")


def _save(wp, post: dict, content: str, keep: bool) -> str:
    """Save the post's content; with `keep` (the helper is installed) WordPress keeps its modified date."""
    if keep:
        return wp.save(post["kind"], post["id"], content, keep_modified=True)
    return wp.save(post["kind"], post["id"], content)


def write(ctx: Ctx, site: Site, wp, post: dict, rec: dict, new: str, keep: bool = False) -> dict:
    """Save `new` over the post (read fresh by the caller) with a backup and a live re-check; restore at once when the
    page stops answering 200 (a page behind a bot challenge before the save counts as answering). Every step's state
    is in `rec`, written before and after the save. `keep`: the helper keeps the modified date (a small engine edit,
    docs/google-2026.md); `kept_modified` records whether it held."""
    from .fixer import write_backup
    raw = post["raw"]
    before_state = _state(_look(rec["url"])[0])
    if before_state == "down":
        rec.update(result="skipped", detail="the live page does not answer 200 before the edit: not touched")
        return rec
    rec["backup"] = write_backup(site, post["id"], ctx.day, [KIND], raw)
    rec.update(result="saving", before_sha=_sha(raw), new_sha=_sha(new), at=store.now().isoformat(timespec="seconds"))
    _put(site.domain, rec)
    from ..wp import NoAccess, WriteConflict, ambiguous
    saved, lost = None, False
    try:
        saved = _save(wp, post, new, keep)
        after = getattr(wp, "last_modified", None)
        rec["kept_modified"] = bool(keep and not (after and post.get("modified") and after != post["modified"]))
    except NoAccess as exc:                # 401/403: WordPress refused the save, nothing was written
        rec.update(result="error", detail=f"WordPress refused the save: {exc}")
        _put(site.domain, rec)
        return rec
    except WriteConflict as exc:           # v20 (C29.A): the post changed since this copy, or the shared lock refused:
        rec.update(result="skipped", detail=f"not saved: {str(exc)[:200]}")   # nothing written, nothing to undo
        _put(site.domain, rec)
        return rec
    except Exception as exc:
        rec["save_error"], lost = f"{type(exc).__name__}: {str(exc)[:160]}", ambiguous(exc)
    receipt = getattr(wp, "last_write_receipt", None)
    if isinstance(receipt, dict) and receipt.get("op") == "save" and str(receipt.get("post_id")) == str(post["id"]):
        rec.update({k: receipt[k] for k in ("request_id", "op_id") if receipt.get(k)})
    if saved is None:                     # the save raised: read the post to know what is there now
        try:
            now = wp.get(post["kind"], post["id"])
        except Exception:
            now = None
        if now is not None and _same(now["raw"], raw) and lost:
            # the answer was lost, not refused: the save may still land (the journal says "unknown"). The record stays
            # "saving": it counts as an edit of the page, and the next run's reconcile reads what became of it (C31.D)
            rec.update(detail=f"outcome unknown: the answer to the save was lost ({rec['save_error']}) and the post does not "
                              "show the change yet; the next run settles it")
            _put(site.domain, rec)
            return rec
        if now is not None and _same(now["raw"], raw):
            rec.update(result="error", detail=f"save failed, nothing changed ({rec.get('save_error', '')})")
            _put(site.domain, rec)
            return rec
        if now is None or not _same(now["raw"], new):
            ok, how = _restore(wp, post, raw, keep)
            rec.update(result="reverted" if ok else "revert_failed", detail=f"the save failed part-way; {how}")
            if not ok:
                _owner_restore_action(ctx, site, rec)
            _put(site.domain, rec)
            return rec
        saved = now["raw"]
    if not _same(saved, new):             # WordPress changed the content on save (filters): never keep that
        ok, how = _restore(wp, post, raw, keep)
        rec.update(result="reverted" if ok else "revert_failed", detail=f"WordPress saved different content; {how}")
        if not ok:
            _owner_restore_action(ctx, site, rec)
        _put(site.domain, rec)
        return rec
    rec["after_sha"] = _sha(saved)
    rec["modified_after"] = getattr(wp, "last_modified", None)
    time.sleep(RECHECK_WAIT)
    live, via = _look(rec["url"])
    state = _state(live)
    if state == "down":
        time.sleep(RECHECK_WAIT)
        live, via = _look(rec["url"])
        state = _state(live)
    rec["http_status"] = live.status
    if state == "down":                   # it answered (or showed a bot challenge) before the save: undo at once
        ok, how = _restore(wp, post, raw, keep)
        rec.update(result="reverted" if ok else "revert_failed", verified=False,
                   detail=f"live page answered HTTP {live.status} after the save; {how}")
        if not ok:
            _owner_restore_action(ctx, site, rec)
    elif state != "ok":
        rec.update(result="unverified", verified=False,
                   detail=f"saved; the live re-check got HTTP {live.status} ({'a bot challenge' if state == 'challenge' else 'no page'}), "
                          "so the change is not verified on the live page")
    else:
        from . import refresh as R
        allok, n, shown = _visible_changes(R.visible(live.text)[0], rec)
        seen = "" if via == "Googlebot" else " (read as a browser)"
        rec.update(result="live" if allok else "saved", verified=allok,
                   detail=(f"every change confirmed on the live page{seen}" if allok
                           else f"saved; live page 200{seen}, {n - shown} of {n} changes not visible yet (cache?)"))
    _put(site.domain, rec)
    return rec


def reconcile(ctx: Ctx, site: Site, wp) -> int:
    """Settle records a stopped run left `saving`: the post as the engine meant to save it -> unconfirmed; as it was
    before -> interrupted; anything else -> interrupted with an owner action (someone else changed it)."""
    n = 0
    for rec in [r for r in history(site.domain) if r.get("fix") == KIND and r.get("result") == "saving"]:
        try:
            post = wp.get(rec.get("kind") or "posts", rec["post_id"])
        except Exception:
            continue
        if post is None:
            continue
        sha = _sha(post["raw"])
        if sha == rec.get("new_sha"):
            rec.update(result="unconfirmed", after_sha=sha, detail="saved by a run that stopped before its live re-check")
        elif sha == rec.get("before_sha"):
            rec.update(result="interrupted", detail="the save never landed: nothing changed")
        else:
            rec.update(result="interrupted", detail="the run stopped around the save and the post now differs from both "
                                                    "copies: check it against the backup")
            _owner_restore_action(ctx, site, rec)
        _put(site.domain, rec)
        n += 1
    return n


def _record_id(site: Site, post_id, day: date) -> str:
    stem = re.sub(r"[^a-z0-9]+", "", site.domain.split(".")[0].lower())[:24] or "site"
    return f"ta-{stem}-{post_id}-{day:%Y%m%d}"


def extractive(ctx: Ctx) -> bool:
    """The answer-first summary is the extractive quick answer (quick_answer), not an AI draft: the owner decided not
    to use any AI provider (sites.yaml ai.provider none)."""
    return bool(getattr(ctx, "ai_off", False) or getattr(getattr(ctx, "cfg", None), "ai_off", False))


def plan_page(ctx: Ctx, site: Site, cand: dict, post: dict, summary_ok: bool = True,
              owner_room: bool = True) -> tuple[str, list[dict], dict | None, str, bool]:
    """(new raw, edit records, a refresh spec for the owner or None, why nothing, whether a summary was asked of the
    drafting provider, or looked for in the page's text) for one fresh post. `summary_ok` False: claims only, no AI
    call. `owner_room` False: today's drafts are used up, so no summary is drafted for a page whose summary would go to
    the owner (YMYL or product). Under the no-AI setting the summary is the extractive quick answer (quick_answer)."""
    from . import refresh as R
    raw = post["raw"]
    cp = claim_plan(raw, post.get("title") or cand.get("title", ""))
    if cand.get("claims") and not cp["edits"]:
        # nothing removable on this version of the post: not read for claims again until it changes (C25.4)
        remember_no_claim(site.domain, cand["url"], post, cp["why"] or "no removable claim", ctx.day)
    if cp["owner"] and cp["edits"]:
        # the cluster is not clean: nothing on this page publishes on its own; the proposed removals go to the owner
        ops = owner_ops(cp["edits"])
        lines = "; ".join(f"remove \"{' '.join(r['sentences'])[:160]}\"" + (" (and the rest of its paragraph)" if r["paragraph_removed"] else "")
                          for r in cp["edits"])
        spec = {"url": cand["url"], "post_id": post["id"], "label": "tier a claims", "why": (
            "Unverifiable first-person money claims, proposed for removal (no new facts). Tier A did not publish them on "
            f"its own because {'; '.join(cp['owner'])[:400]}. Proposed: {lines}"[:1500]),
            "target_queries": [], "ops": ops, "evidence_needed": [], "sources": [], "seo_title": "",
            "meta_description": "", "based_on_modified": post.get("modified", "")}
        return raw, [], spec, "claims need the owner: " + "; ".join(cp["owner"])[:300], False
    removals, why = cp["edits"], cp["why"]
    if cp["owner"]:
        removals, why = [], "the owner decides: " + "; ".join(cp["owner"])[:300]
    edits = [{"type": "claim_removed", "sentences": r["sentences"], "paragraph_before": r["paragraph_before"][:1200],
              "paragraph_after": r["paragraph_after"][:1200], "paragraph_removed": r["paragraph_removed"]} for r in removals]
    new = apply_edits(raw, removals) if removals else raw
    owner_spec = None
    notes = [why] if why else []
    tried = False
    title = post.get("title") or cand.get("title", "")
    opens = summary_ok and cand.get("summary") and opens_with_answer(new, cand.get("question") or title)
    if opens:
        # the audit's finding is older than the post: nothing to add, and the page is not read again for
        # SUMMARY_RETRY_DAYS (a morning would otherwise re-read every such page before it reached one to change)
        notes.append("summary: the page already opens with an answer")
        note_summary_failure(site.domain, cand["url"], ctx.day, "the page already opens with an answer")
    elif summary_ok and cand.get("summary"):
        _, spot = place_summary(new, "x")
        page = R.page_text(new)
        h2s = [R.visible(m.group(0))[0].strip() for m in re.finditer(r"<h2\b[^>]*>.*?</h2\s*>", new, re.I | re.S)]
        guarded = cand.get("ymyl") or is_ymyl(title, cand.get("h1", ""), cand["url"], cand.get("categories", ()),
                                              headings=h2s, body=page)[0] or is_product(title, cand.get("h1", ""), cand["url"], raw)[0]
        if spot:
            notes.append(f"summary: {spot}")
            note_summary_failure(site.domain, cand["url"], ctx.day, spot)    # a layout does not change by tomorrow
        elif guarded and not owner_room:
            notes.append("summary: the page's summary would wait for the owner and today's drafts are used up")
        else:
            tried = True
            quick = extractive(ctx)
            if quick:
                text, problem, qinfo = quick_answer(new, title, cand.get("question", ""), cand.get("queries", ()),
                                                    cand.get("h1", ""))
                by = None
            else:
                text, problem, by = draft_summary(ctx, cand["url"], title, cand.get("question", ""), page)
            ymyl, term = is_ymyl(title, cand.get("h1", ""), cand["url"], cand.get("categories", ()), headings=h2s,
                                 body=page, summary=text)
            product, pwhy = is_product(title, cand.get("h1", ""), cand["url"], raw, text)
            if text and (ymyl or product):
                topic = f"its topic is YMYL (\"{term}\")" if ymyl else f"it is {pwhy}" if pwhy.startswith("a ") else pwhy
                owner_spec = {"url": cand["url"], "post_id": post["id"], "label": "tier a summary", "why": (
                    (f"Quick answer: {len(sentences(text))} sentence(s) copied word for word from the page's own text, "
                     f"placed at the top. " if quick else "Answer-first summary built only from the page's own text. ")
                    + f"It waits for your fact check because {topic} (Tier A publishes summaries on its own only on other pages)."),
                    "target_queries": [cand["question"]] if cand.get("question") else [],
                    "ops": [{"op": "insert_at_start", "match": "", "html": f"<p>{H.escape(text, quote=False)}</p>",
                             "required": True, "allow_drop": []}], "evidence_needed": [], "sources": [],
                    "seo_title": "", "meta_description": "", "based_on_modified": post.get("modified", "")}
                if by:
                    owner_spec["drafted_by"] = by
            elif text:
                placed, spot = place_summary(new, text)
                if spot:
                    notes.append(f"summary: {spot}")
                else:
                    new = placed
                    e = {"type": "summary_added", "after": text}
                    if by:
                        e["drafted_by"] = by
                    if quick:
                        e.update(method="extractive", copied_from=qinfo)
                    edits.append(e)
            else:
                notes.append(f"summary: {problem}")
                if problem != "no drafting provider":
                    note_summary_failure(site.domain, cand["url"], ctx.day, problem)
    return new, edits, owner_spec, "; ".join(notes), tried


def page_queries(domain: str, top: int = 5) -> dict[str, list[str]]:
    """norm_url -> the page's top Search Console queries by impressions (Google, then Bing), for the quick answer."""
    try:
        from ..searchdata import load as load_search
        sd = load_search(domain)
    except Exception:
        return {}
    agg: dict[str, dict[str, float]] = {}
    for q in list(getattr(sd, "queries", []) or []) + list(getattr(sd, "bing_queries", []) or []):
        page, text = str(q.get("page") or ""), str(q.get("query") or "").strip().lower()
        if page and text:
            d = agg.setdefault(norm_url(page), {})
            d[text] = d.get(text, 0.0) + float(q.get("impressions") or 0)
    return {k: [t for t, _ in sorted(v.items(), key=lambda kv: (-kv[1], kv[0]))[:top]] for k, v in agg.items()}


def held(ctx: Ctx, site: Site) -> bool:
    """True when run() writes nothing for the site today: the site is paused. A Google update hold does not stop
    Tier A (2026-12-09): its edits add no fact and judge no traffic change (removing fabricated money claims, an
    answer-first summary in the page's own words); the update hold is for judging changes, and impact leaves edits
    made during a rollout out of its verdicts (confounded)."""
    from .. import control
    return site.domain in control.settings()["paused"]


def run(ctx: Ctx, site: Site, apply: bool, posts: list[dict] | None = None, reserve: int = 0,
        deferred: list[dict] | None = None) -> dict:
    """Tier A for one site (see the module docstring). Returns counts for the refresh step's run summary.
    `reserve`: drafts of today's drafts_per_site_per_day the refresh drafting is expected to take (it comes first);
    `deferred`: a list to hold the owner drafts planned here, written by write_owner_drafts after the refresh drafts
    (None: written at once)."""
    from . import refresh as R
    from .fixer import _own_hold, _sibling_hold, own_edits
    from ..wp import NoAccess, WordPress, auth_for
    t_start = time.monotonic()
    timing = {"select": 0.0, "reads": 0.0, "plan": 0.0, "writes": 0.0, "posts_read": 0}   # v15: where the time went
    out: dict = {}
    plan = {"day": str(ctx.day), "picked": [], "skipped": [], "owner": []}
    if posts:
        plan["sections"] = [{"url": p["url"], "findings": f} for p in posts if (f := section_findings(p.get("html", "")))][:100]
        out["sections_flagged"] = len(plan["sections"])
    held, why = False, ""          # no Google update hold for Tier A: see held()
    from .. import control
    if site.domain in control.settings()["paused"]:
        held, why = True, "site paused"
    sel: dict = {}
    cands = [] if held else candidates(site, ctx.day, sel, posts)
    plan["candidates"] = len(cands)
    if sel.get("claims_remembered"):
        plan["claims_remembered"] = out["tier_a_claims_remembered"] = sel["claims_remembered"]
    timing["select"] = round(time.monotonic() - t_start, 1)
    plan["ymyl_pages"] = sum(1 for c in cands if c["ymyl"])
    if held:
        out["held"] = why
        plan["held"] = why
    wp = WordPress(site.domain) if (apply and not held and auth_for(site.domain)) else None
    if apply and not held and wp is None:
        out["waiting"] = "no WP_AUTH secret"
    cap = daily_cap(ctx.cfg)
    if wp is not None:
        try:
            reconcile(ctx, site, wp)
        except Exception as exc:
            ctx.log(f"[{site.domain}] tier A reconcile: {type(exc).__name__}: {str(exc)[:120]}")
        rows = history(site.domain)
        used = attempts_today(rows, ctx.day)
        mine = own_edits(site, ctx.day, rows)
        drafted = tries = quick_tries = 0
        quick = extractive(ctx)
        if quick:
            queries = page_queries(site.domain)
            cands = [{**c, "queries": queries.get(norm_url(c["url"]), [])} for c in cands]
        # AI: this site's share of the run's budget (the refresh drafts after this keep theirs), the run's clock
        ai_start, share = R.ai_used(ctx), R.ai_share(ctx)
        summary_cap = min(SUMMARY_TRIES, max(0, share - R.drafts_per_day(ctx.cfg)))
        # dates: with the helper these small edits keep the modified date; without it they share the fixer's daily
        # cap of date-moving saves (non_substantive_daily_cap)
        keep = "keep_modified" in (wp.helper_features() if hasattr(wp, "helper_features") else frozenset())
        from .fixer import moved_today
        # a helper save whose date moved anyway counts too, and then the helper is not trusted for the rest of the run
        date_room = max(0, ctx.cfg.daily_cap_for(site) - moved_today(site, ctx.day))
        moved_anyway = False

        def owner_room(reserved: bool = True) -> bool:
            # the refresh drafts come first: an AI call for a summary the owner must check is made only with room
            # beside what they are expected to take (`reserve`); a planned draft waits for what they leave
            # (write_owner_drafts). Drafts planned this run count too.
            pending = len(deferred) if deferred is not None else 0
            return (R.drafts_per_day(ctx.cfg) - R.drafted_today(R.load(site.domain), ctx.day)
                    - (reserve if reserved else 0) - pending) > 0

        for cand in cands:
            if used >= cap:
                plan["skipped"].append({"url": cand["url"], "reason": f"daily cap ({cap} pages a day)"})
                break
            if date_room <= 0 and (not keep or moved_anyway):
                plan["skipped"].append({"url": cand["url"], "reason": (
                    "the AEO helper did not keep the modified date and " if keep else "no AEO helper and ")
                    + "today's date-moving saves are used up (non_substantive_daily_cap)"})
                break
            room = owner_room()
            if quick:     # no AI provider (owner decision): the quick answer costs no AI budget, only page reads
                summary_ok = quick_tries < QUICK_TRIES and not (cand["ymyl"] and not room)
            else:
                summary_ok = (ctx.drafter.available and tries < summary_cap and R.ai_time_left()
                              and R.ai_used(ctx) - ai_start < share and not (cand["ymyl"] and not room))
            if not cand["claims"] and not summary_ok:
                continue                  # a summary-only page needs a provider (and this run's AI budget)
            if quick and cand["summary"] and not asks_question(cand.get("title", ""), cand.get("h1", ""), cand.get("question", "")):
                # the quick answer needs a title or H1 that asks (quick_answer): judged on the audit's title and H1
                # before the post is read, and not looked at again for SUMMARY_RETRY_DAYS (v15, C25.4)
                note_summary_failure(site.domain, cand["url"], ctx.day, "the title asks no question (the audit's title and H1)")
                if not cand["claims"]:
                    plan["skipped"].append({"url": cand["url"], "reason": "summary: the title asks no question (not read)"})
                    continue
                cand = {**cand, "summary": False}
            reason = _sibling_hold(site, cand["url"], ctx.day) or _own_hold(mine, cand["url"])
            if reason:
                plan["skipped"].append({"url": cand["url"], "reason": reason})
                continue
            # v25 (C36): no post is read for an edit that could not be sent (budget, slots, churn), nor for a page
            # that is noindexed or whose address redirects
            from .. import allocation, pagestate
            if apply and (reason := allocation.gate(site.domain, KIND, ctx.day)):
                plan["skipped"].append({"url": cand["url"], "reason": reason})
                out["write_wait"] = reason
                break
            # the gate the allocation's bids share (churn, holdout, one kind per page, page state), then before a
            # write one capped live look: Google's verdict is never live (C36.C)
            # the answer-first summary is an optional edit (holdout, churn, one kind per page): when the gate refuses
            # it, only the claim removal (never held back) goes on
            reason = (allocation.writable(site.domain, KIND, cand["url"], ctx.day, claims=False)
                      if apply else pagestate.blocked(site.domain, cand["url"], ctx.day, live_only=True))
            if apply and reason and cand.get("claims"):
                cand = {**cand, "summary": False}
                reason = allocation.writable(site.domain, KIND, cand["url"], ctx.day, claims=True)
            if reason:
                plan["skipped"].append({"url": cand["url"], "reason": reason})
                continue
            if apply and (reason := pagestate.check_before_save(site.domain, cand["url"], ctx.day)):
                plan["skipped"].append({"url": cand["url"], "reason": reason})
                continue
            t_read = time.monotonic()
            try:
                post = wp.find(cand["url"])
            except NoAccess as exc:
                out["error"] = f"WordPress refused: {exc}"
                break
            except Exception as exc:
                plan["skipped"].append({"url": cand["url"], "reason": f"post not read ({type(exc).__name__})"})
                continue
            finally:
                timing["reads"] += time.monotonic() - t_read
                timing["posts_read"] += 1
            if not post or norm_url(post["link"]) != norm_url(cand["url"]):
                plan["skipped"].append({"url": cand["url"], "reason": "no published post at this address"})
                continue
            reason = _sibling_hold(site, cand["url"], ctx.day, post["id"]) or _own_hold(mine, cand["url"], post["id"])
            if reason:
                plan["skipped"].append({"url": cand["url"], "reason": reason})
                continue
            if cand["summary"] and not cand["ymyl"]:
                cand = {**cand, **_topic(wp, post, cand)}   # the post's categories count too (a summary only)
            summary_ok = summary_ok and not (cand["ymyl"] and not room)
            t_plan = time.monotonic()
            new, edits, owner_spec, note, tried = plan_page(ctx, site, cand, post, summary_ok, owner_room=room)
            timing["plan"] += time.monotonic() - t_plan
            if quick:
                # every post read for a quick answer counts (read, judged, or found already answered): a bounded morning
                quick_tries += bool(cand["summary"])
                if tried:
                    _bump(out, "tier_a_quick_answer_tried")
            else:
                tries += tried
            label = owner_spec.pop("label", "tier a summary") if owner_spec else ""
            kept = next((r for r in R.load(site.domain) if norm_url(r.get("url") or "") == norm_url(cand["url"])
                         and r.get("status") in ("stale", "failed")), None) if owner_spec else None
            if kept is not None:          # an older draft the owner may still want to see is never overwritten
                note = "; ".join(x for x in (note, f"owner draft not written: {kept['id']} is {kept['status']} on this page") if x)
                if label == "tier a summary":   # the AI was asked: not again tomorrow for a draft that cannot be written
                    note_summary_failure(site.domain, cand["url"], ctx.day, f"owner draft not written: {kept['id']} is {kept['status']}")
                owner_spec = None
            if owner_spec:
                item = {"spec": owner_spec, "label": label, "raw": post["raw"], "url": cand["url"]}
                if not owner_room(reserved=False):
                    note = "; ".join(x for x in (note, "owner draft not written: today's drafts are used up") if x)
                    _no_room(ctx, site, item)
                elif deferred is not None:  # written after the refresh drafts, which come first (refresh.run)
                    deferred.append(item)
                else:
                    rid = _write_owner_draft(ctx, site, item)
                    drafted += 1
                    plan["owner"].append({"url": cand["url"], "refresh": rid, "why": _owner_why(label)})
            if not edits:
                plan["skipped"].append({"url": cand["url"], "reason": note or "nothing to change on the post"})
                continue
            problem = _guard(post["raw"], new)
            if problem:
                plan["skipped"].append({"url": cand["url"], "reason": problem})
                continue
            rec = {"id": _record_id(site, post["id"], ctx.day), "fix": KIND, "date": str(ctx.day), "url": cand["url"],
                   "post_id": post["id"], "kind": post["kind"], "edits": edits, "ymyl": cand["ymyl"],
                   "words_before": R._words(post["raw"]), "words_after": R._words(new), "modified_before": post.get("modified")}
            if note:
                rec["note"] = note
            check = _validate(ctx, site, rec)
            if check:
                plan["skipped"].append({"url": cand["url"], "reason": check})
                continue
            t_write = time.monotonic()
            try:
                write(ctx, site, wp, post, rec, new, keep=keep)
            except NoAccess as exc:
                rec.update(result="error", detail=f"WordPress refused: {exc}")
                _put(site.domain, rec)
            finally:
                timing["writes"] += time.monotonic() - t_write
            if rec.get("result") == "skipped":
                plan["skipped"].append({"url": cand["url"], "reason": rec.get("detail", "")})
                continue
            if wp.last_write_sent() if hasattr(wp, "last_write_sent") else rec.get("result") not in ("error",):
                from .. import allocation
                allocation.spend(site.domain, KIND, ctx.day, url=cand["url"])
            used += 1
            if not rec.get("kept_modified") and rec.get("result") not in ("error", "skipped"):
                date_room -= 1
                moved_anyway = moved_anyway or keep
            mine = own_edits(site, ctx.day)
            plan["picked"].append({"url": cand["url"], "id": rec["id"], "result": rec.get("result")})
            _bump(out, f"tier_a_{rec.get('result')}")
            ctx.log(f"[{site.domain}] tier A {rec['id']}: {rec.get('result')} {rec.get('detail', '')}")
        if drafted:
            out["tier_a_owner_drafts"] = drafted
    plan["counts"] = {k: v for k, v in out.items() if isinstance(v, int)}
    timing = {k: (round(v, 1) if isinstance(v, float) else v) for k, v in timing.items()}
    timing["seconds"] = round(time.monotonic() - t_start, 1)
    plan["timing"] = out["tier_a_timing"] = timing
    store.write_json(store.data("tier_a", f"{site.domain}.json"), plan)
    return out


def _owner_why(label: str) -> str:
    return "claims need the owner" if label == "tier a claims" else "summary needs the owner"


def _no_room(ctx: Ctx, site: Site, item: dict) -> None:
    """An owner draft that today's drafts budget leaves no room for. A summary was an AI call: its page waits
    SUMMARY_RETRY_DAYS (note_summary_failure), so the same call is not repeated every morning."""
    if item["label"] == "tier a summary":
        note_summary_failure(site.domain, item["url"], ctx.day, "summary for the owner not written: today's drafts were used up")


def _write_owner_draft(ctx: Ctx, site: Site, item: dict) -> str:
    """Queue one Tier A owner draft (refresh record) with its preview against the post it was planned on."""
    from . import refresh as R
    rec = R.add(site.domain, item["spec"], ctx.day, item["label"])
    items = R.load(site.domain)
    rec = next(r for r in items if r["id"] == rec["id"])
    pv = R.preview(rec, item["raw"], R.live_urls(site.domain) | {norm_url(item["url"])}, ctx.day, "raw post")
    if pv.get("ok"):
        from . import previews
        rec["preview_file"] = previews.write(rec, R.page_text(item["raw"]), R.page_text(pv["result"].raw), ctx.day)
    else:
        rec["status"] = "failed"
    R.save(site.domain, items)
    return rec["id"]


def write_owner_drafts(ctx: Ctx, site: Site, deferred: list[dict]) -> int:
    """The owner drafts Tier A planned this morning, written after the refresh drafts (Tier B first within
    drafting.drafts_per_site_per_day: Tier A's use what is left). Returns how many were written."""
    from . import refresh as R
    if not deferred:
        return 0
    path = store.data("tier_a", f"{site.domain}.json")
    plan = store.read_json(path, {}) or {}
    plan = plan if isinstance(plan, dict) else {}
    n = 0
    for item in deferred:
        items = R.load(site.domain)
        taken = next((r for r in items if norm_url(r.get("url") or "") == norm_url(item["url"])
                      and r.get("status") in ("drafted", "approved", "stale", "failed")), None)
        if taken is not None:               # a refresh draft of this page came first: never overwritten
            plan.setdefault("skipped", []).append({"url": item["url"], "reason": f"owner draft not written: {taken['id']} "
                                                                                 f"is {taken['status']} on this page"})
            continue
        if R.drafts_per_day(ctx.cfg) - R.drafted_today(items, ctx.day) <= 0:
            _no_room(ctx, site, item)
            plan.setdefault("skipped", []).append({"url": item["url"], "reason": "owner draft not written: today's drafts "
                                                                                 "went to the refresh drafts"})
            continue
        rid = _write_owner_draft(ctx, site, item)
        n += 1
        plan.setdefault("owner", []).append({"url": item["url"], "refresh": rid, "why": _owner_why(item["label"])})
    if n:
        plan.setdefault("counts", {})["tier_a_owner_drafts"] = n
    store.write_json(path, plan)
    return n


def _validate(ctx: Ctx, site: Site, rec: dict) -> str:
    """The portfolio-growth-command-center action-plan check every engine write passes (fixer.validate_plan, fail
    closed): '' when the write may go ahead, else why not."""
    from .fixer import validate_plan
    kinds = sorted({e["type"] for e in rec["edits"]})
    action = {"title": f"{KIND} ({', '.join(kinds)}) on {rec['url']}", "target": rec["url"], "action_type": "content-edit",
              "evidence": ("aeo.quality flags an unverifiable first-person money claim; the audit says the page does not "
                           "answer its question first (no new facts: owner decision 2026-12-08)"),
              "validation": "re-fetch the page past caches: HTTP 200, removed sentences gone, the summary shown",
              "permission_level": "P3", "risk": "low",
              "backup": f"backups/{site.domain}/{rec['post_id']}-{ctx.day}-{KIND}.html.gz before the save; WordPress keeps a revision",
              "rollback": f"python -m aeo revert-content {rec['id']} --site {site.domain} (done at once if the re-check fails)",
              "success_metric": "page clicks and impressions against the rest of the site (impact module)",
              "observation_window": "28 days"}
    res = validate_plan([action])
    if res.get("status") == "blocked":
        return "blocked by the action-plan safety check: " + "; ".join(res.get("errors") or [])[:200]
    return ""


def _topic(wp, post: dict, cand: dict) -> dict:
    """{"ymyl", "ymyl_term", "categories"} with the post's category names (WordPress.categories). Categories that
    cannot be read count as YMYL: an unknown topic waits for the owner."""
    try:
        cats = wp.categories(post["kind"], post["id"])
    except Exception as exc:
        return {"ymyl": True, "ymyl_term": f"categories not read ({type(exc).__name__})"}
    hit, term = is_ymyl(post.get("title") or cand.get("title", ""), cand.get("h1", ""), cand["url"], cats)
    return {"ymyl": hit, "ymyl_term": term, "categories": cats[:10]}


def _bump(out: dict, k: str) -> None:
    out[k] = out.get(k, 0) + 1


# ---------------- undo ----------------

@_lock_undo   # v20 review: an owner undo goes ahead without a reachable lock store (never over another engine's lock)
def revert(ctx: Ctx, site: Site, record_id: str, apply: bool = True) -> dict:
    """`aeo revert-content <id> --site D`: put back the content a Tier A edit replaced, from its backup, while the post
    is still exactly what the engine saved (after_sha). Anything else is refused, nothing written: the post changed
    since (an owner edit or another fix), so the backup would undo that too. The record gets `undone`, and a
    content_revert record is written for impact tracking and the engine-save logs."""
    from .fixer import read_backup
    from ..wp import WordPress, auth_for
    rows = history(site.domain)
    rec = next((r for r in rows if r.get("fix") == KIND and r.get("id") == record_id), None)
    if rec is None:
        return {"result": "refused", "detail": f"no Tier A record {record_id} on {site.domain}"}
    if rec.get("undone"):
        return {"result": "refused", "detail": f"{record_id} was already undone on {rec['undone'].get('date')}"}
    if rec.get("result") not in DONE:
        return {"result": "refused", "detail": f"{record_id} is {rec.get('result')}: nothing of it is on the post"}
    backup = read_backup(rec.get("backup") or "")
    if backup is None:
        return {"result": "refused", "detail": f"the backup {rec.get('backup')} is gone: restore from WordPress revisions"}
    if _sha(backup) != rec.get("before_sha"):
        return {"result": "refused", "detail": "the backup is not the content this edit replaced: restore from WordPress revisions"}
    if not auth_for(site.domain):
        return {"result": "refused", "detail": "no WP_AUTH secret for this site"}
    wp = WordPress(site.domain)
    post = wp.get(rec.get("kind") or "posts", rec["post_id"])
    if post is None:
        return {"result": "refused", "detail": "the post is not published any more"}
    sha = _sha(post["raw"])
    # what the engine saved, or what WordPress kept from an earlier revert attempt that read back different
    known = {rec.get("after_sha"), (rec.get("revert_attempt") or {}).get("sha")} - {None}
    if sha not in known and not (rec.get("after_sha") is None and sha == rec.get("new_sha")):
        return {"result": "refused", "detail": f"the post changed since the engine's edit; restore it by hand from {rec.get('backup')} "
                                               "or WordPress revisions, keeping the newer changes"}
    if not apply:
        return {"result": "planned", "detail": f"would restore post {post['id']} from {rec['backup']}"}
    keep = "keep_modified" in (wp.helper_features() if hasattr(wp, "helper_features") else frozenset())
    try:
        saved = _save(wp, post, backup, keep)
    except Exception as exc:              # nothing recorded as undone: read the post before trying again
        return {"result": "error", "detail": f"the restore save failed ({type(exc).__name__}: {str(exc)[:160]}); "
                                             "check the post: running the command again refuses if it changed"}
    ok = _same(saved, backup)
    if not ok:                            # not undone: the owner checks the post; the command may be run again
        rec["revert_attempt"] = {"date": str(ctx.day), "sha": _sha(saved)}
        _put(site.domain, rec)
        store.add_action(site.domain, f"Undo of Tier A edit {record_id} on {rec['url']}: WordPress saved different content "
                         f"than the backup. Check the post against {rec.get('backup')} (WordPress → Revisions); "
                         f"`python -m aeo revert-content {record_id} --site {site.domain}` may be run again",
                         "refresh", ctx.owner, key=f"tier-a-revert-{site.domain}-{rec.get('post_id')}")
        return {"result": "error", "retryable": True,
                "detail": "WordPress saved different content than the backup: not undone; check the post, then run the "
                          "command again"}
    live, _ = _look(rec["url"])
    after = getattr(wp, "last_modified", None)
    out = {"id": f"tr-{record_id.removeprefix('ta-')}-{ctx.day:%Y%m%d}", "fix": REVERT_KIND, "date": str(ctx.day),
           "at": store.now().isoformat(timespec="seconds"), "url": rec["url"], "post_id": post["id"], "kind": post["kind"],
           "of": record_id, "http_status": live.status,
           "kept_modified": bool(keep and not (after and post.get("modified") and after != post["modified"])),
           "result": "unverified", "detail": "restored from the backup; the live re-check could not read the page"}
    if _state(live) == "ok":   # v13: "live" only when the undo shows on the page, not for any 200
        from . import refresh as R
        seen = _undo_visible(R.visible(live.text)[0], rec)
        out.update(result="live" if seen else "saved",
                   detail="restored from the backup; confirmed on the live page" if seen
                   else "restored from the backup; live page 200, the undo is not visible yet (cache?)")
    _put(site.domain, out)
    rec["undone"] = {"date": str(ctx.day), "by": "owner", "result": out["result"]}
    _put(site.domain, rec)
    return out


def recent_records(domain: str, day: date, days: int = 60) -> list[dict]:
    """Tier A records of the last `days` days, newest first, for the dashboard."""
    since = str(day - timedelta(days=days))
    rows = [r for r in history(domain) if r.get("fix") in (KIND, REVERT_KIND) and str(r.get("date") or "") >= since]
    return sorted(rows, key=lambda r: (str(r.get("date")), str(r.get("id"))), reverse=True)


def dumps(rec: dict) -> str:
    return json.dumps(rec, ensure_ascii=False)
