"""AI-answer intelligence (daily, after the lost-citation alert): what the stored answers of the last WINDOW_DAYS say
beyond "named" and "cited". No engine call and no network: it reads data/answers/<domain>/*.jsonl, Search Console
files, the audit and the corpus cache, and writes data/answer-intel/<domain>.json and
reports/<day>/answer-intel-<domain>.md. Without fresh answers (no engine key set, as in production today) it writes
nothing and returns {"skipped": ...}.

Every number here is an API observation (engines.OBSERVATION): what the providers' developer APIs answered with web
search on, never a measurement of the consumer ChatGPT, Claude, Gemini or Perplexity apps or of Google AI Overviews.
Only fresh observations count: a copy reused from an earlier call (cached=true, answers.fresh) and an answer that
failed are left out everywhere.

Discovery = category and buyer questions. Brand questions ("What is <brand>?") name the brand by construction, so
they are never in a discovery number: share of voice, discovery visibility, fan-out gaps and open questions read
discovery questions only, and every one of them carries SCOPE. Brand questions feed the accuracy check only.

  share_of_voice  per cited domain: citations (each distinct URL once per answer), share of all citations, answers
                  citing it and its answer rate; overall and per engine, plus a platform breakdown by kind
                  (answer_text.platform: own site, competitors, reddit.com, youtube.com, forums, review/directory sites,
                  marketplaces, reference, social, other).
  visibility      per engine and overall (discovery): answers, mentioned, cited, recommended, mean list rank where
                  ranked, mean first-citation place where cited.
  fanout          the engines' own web searches (answers' `searches`), grouped by key words; a search is recurring in
                  RECUR_MIN+ answers. Each recurring one is checked against the site: answered when a page ranks top
                  10 on Google for a matching Search Console query, or a page's title/H1/H2s hold its key words
                  (demand.COVERS), or a post's text is close to it (demand.COVER_COS); not judged without page data;
                  otherwise a gap. Gaps go to the panel refresh as candidate questions (proposals only: the panel
                  changes only with the owner's approval); a demand brief whose topic a recurring search asks too is
                  marked with it (annotate_briefs: evidence, never a brief of its own).
  open_questions  discovery questions whose latest answer per engine recommends no site (answer_text put_forward:
                  no list item names a site, and the site itself is not recommended), or only forums and aggregators
                  (answer_text.AGGREGATORS): listed as opportunities, ranked by matched Search Console impressions where
                  known (est.; unknown demand last).
  accuracy        brand questions: statements that contradict a fact the canonical record (entity.canonical) holds,
                  with the cited URLs the claim most likely came from (answer_text.claim_sources). Each distinct
                  contradiction is one owner action "trace and correct the source" (source ACTION_SOURCE, at most
                  MAX_ACTIONS new per run; event-style: never swept, expired by priority.expire_events). No entity
                  block in sites.yaml: nothing is compared, and the file says so.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date, timedelta

from .. import answer_text, store
from .. import corpus as wpcorpus
from ..config import Site, clean_url, host_of
from ..engines import OBSERVATION
from . import Ctx
from .answers import brand_pattern, competitor_names, enrich, load_answers

WINDOW_DAYS = 28
DISCOVERY = ("category", "buyer")
SCOPE = "discovery questions only (category + buyer); brand questions are never in a discovery rate"
RECUR_MIN = 2
MAX_DOMAINS = 25
MAX_FANOUT = 40
MAX_OPEN = 30
MAX_ACTIONS = 3
ACTION_SOURCE = "answer accuracy"
FOLDER = "answer-intel"


def path(domain: str):
    return store.data(FOLDER, f"{domain}.json")


def load(domain: str) -> dict:
    doc = store.read_json(path(domain), {}) or {}
    return doc if isinstance(doc, dict) else {}


# ---------------- inputs ----------------

def window_rows(site: Site, day: date, competitors: list[str]) -> list[dict]:
    """Fresh, answered rows of the window, with answer_text's fields (read again for rows stored before them)."""
    rows = [a for a in load_answers(site.domain, day - timedelta(days=WINDOW_DAYS - 1), day, fresh_only=True)
            if not a.get("error") and a.get("text")]
    for a in rows:
        if "put_forward" not in a or "position" not in a:
            enrich(a, site, competitors)
    return rows


def competitor_hosts(names: list[str]) -> list[str]:
    return [n for n in names if "." in n]


def _rate(n: int, d: int) -> float | None:
    return round(n / d, 4) if d else None


def _mean(xs: list) -> float | None:
    xs = [x for x in xs if isinstance(x, (int, float))]
    return round(sum(xs) / len(xs), 2) if xs else None


# ---------------- share of voice ----------------

def _sov(rows: list[dict], site: Site, comps: list[str]) -> dict:
    cites: Counter = Counter()
    answers: Counter = Counter()
    kinds: dict[str, Counter] = defaultdict(Counter)
    plat_c: Counter = Counter()
    plat_a: Counter = Counter()
    for a in rows:
        urls = {}
        for c in a.get("citations") or []:
            if c.get("url"):
                urls.setdefault(clean_url(c["url"]), c["url"])
        seen_hosts, seen_kinds = set(), set()
        for u in urls.values():
            h = host_of(u)
            if not h:
                continue
            k = answer_text.platform(h, site, comps, u)
            cites[h] += 1
            kinds[h][k] += 1
            plat_c[k] += 1
            seen_hosts.add(h)
            seen_kinds.add(k)
        answers.update(seen_hosts)
        plat_a.update(seen_kinds)
    total = sum(cites.values())
    doms = [{"domain": h, "kind": kinds[h].most_common(1)[0][0], "citations": n, "share": _rate(n, total),
             "answers": answers[h], "answer_rate": _rate(answers[h], len(rows))}
            for h, n in sorted(cites.items(), key=lambda kv: (-kv[1], kv[0]))]
    platforms = {k: {"citations": plat_c[k], "share": _rate(plat_c[k], total), "answers": plat_a[k],
                     "answer_rate": _rate(plat_a[k], len(rows))} for k in answer_text.KINDS}
    return {"answers": len(rows), "citations": total, "domains": doms[:MAX_DOMAINS], "platforms": platforms}


def share_of_voice(rows: list[dict], site: Site, comps: list[str]) -> dict:
    """Share of voice per cited domain over discovery rows (`rows` must be discovery rows), overall and per engine."""
    engines = sorted({a.get("engine", "?") for a in rows})
    return {"scope": SCOPE, "observation": OBSERVATION, "overall": _sov(rows, site, comps),
            "engines": {e: _sov([a for a in rows if a.get("engine") == e], site, comps) for e in engines}}


def _vis(rows: list[dict]) -> dict:
    pos = [a.get("position") or {} for a in rows]
    return {"answers": len(rows), "mentioned": sum(bool(a.get("mentioned", a.get("named"))) for a in rows),
            "cited": sum(bool(a.get("cited")) for a in rows), "recommended": sum(bool(a.get("recommended")) for a in rows),
            "ranked": sum(1 for p in pos if p.get("rank")), "avg_rank": _mean([p.get("rank") for p in pos]),
            "avg_citation": _mean([p.get("citation") for p in pos])}


def visibility(rows: list[dict]) -> dict:
    engines = sorted({a.get("engine", "?") for a in rows})
    return {"scope": SCOPE, "overall": _vis(rows), "engines": {e: _vis([a for a in rows if a.get("engine") == e]) for e in engines}}


# ---------------- Search Console and pages ----------------

def _stems(text: str) -> frozenset:
    from .demand import stems_of
    return frozenset(stems_of(text))


def _matches(a: frozenset, b: frozenset) -> bool:
    """Two searches ask the same: two key words shared at least, and one holds the other or they share most words."""
    shared = len(a & b)
    if shared < min(2, len(a), len(b)) or not shared:
        return False
    return a <= b or b <= a or shared / len(a | b) >= 0.6


class SitePages:
    """Search Console queries (demand.load_queries: branded ones left out) and the site's pages (demand.site_docs)."""

    def __init__(self, site: Site):
        from .demand import load_queries, site_docs
        from .links import TfIdf
        try:
            self.queries, self.coverage = load_queries(site)
        except Exception:          # missing or unreadable search data: demand is unknown, never zero
            self.queries, self.coverage = {}, {}
        audit = store.read_json(store.data("audit", f"{site.domain}.json"), {}) or {}
        self.docs = site_docs(site, audit if isinstance(audit, dict) else {}, wpcorpus.load(site.domain))
        self.tf = TfIdf({k: d["text"] for k, d in self.docs.items()}) if self.docs else None
        self.qstems = {q: _stems(q) for q in self.queries}

    def demand(self, text: str) -> tuple[float | None, list[str]]:
        """Impressions of the Search Console queries that ask the same as `text` (None without Search Console data)."""
        if not self.queries:
            return None, []
        s = _stems(text)
        hit = [q for q, qs in self.qstems.items() if qs and _matches(qs, s)]
        return float(sum(self.queries[q]["impressions"] for q in hit)), sorted(hit, key=lambda q: -self.queries[q]["impressions"])[:5]

    def answer(self, text: str) -> dict:
        """{"verdict": "answered" | "gap" | "unknown", "page", "why", "impressions"} for one search."""
        from .demand import COVER_COS, COVERS, MIN_TEXT_WORDS, TOP, coverage
        from .links import TfIdf
        s = set(_stems(text))
        imp, hit = self.demand(text)
        pages: dict[str, list[float]] = {}
        for q in hit:
            for url, (pi, _, wpos) in self.queries[q]["pages"].items():
                p = pages.setdefault(url, [0.0, 0.0])
                p[0], p[1] = p[0] + pi, p[1] + wpos
        ranked = sorted(((p[1] / p[0], u) for u, p in pages.items() if u and p[0]), key=lambda t: t[0])
        if ranked and ranked[0][0] <= TOP:
            return {"verdict": "answered", "page": ranked[0][1], "impressions": imp,
                    "why": f"ranks {ranked[0][0]:.1f} on Google for \"{hit[0]}\""}
        if not self.docs:
            return {"verdict": "unknown", "page": "", "impressions": imp, "why": "not judged: no audit or corpus page data"}
        vec = self.tf.vector(text) if self.tf else {}
        best = (0.0, 0.0, "")
        for k, d in self.docs.items():
            cov = coverage(s, d["heads"])
            sim = TfIdf.cosine(vec, self.tf.vectors[k]) if self.tf and k in self.tf.vectors else 0.0
            if cov >= COVERS:
                return {"verdict": "answered", "page": d["url"], "impressions": imp, "why": "its title, H1 or slug hold the search's key words"}
            if sim >= COVER_COS and len(d["text"].split()) >= MIN_TEXT_WORDS:
                return {"verdict": "answered", "page": d["url"], "impressions": imp, "why": f"its text is close (similarity {sim:.2f})"}
            if (cov, sim) > best[:2]:
                best = (cov, sim, d["url"])
        return {"verdict": "gap", "page": best[2], "impressions": imp,
                "why": "no page answers it" + (f" (nearest {best[2]}, {best[0]:.0%} of its key words)" if best[2] else "")}


# ---------------- fan-out searches ----------------

def fanout(rows: list[dict], pages: SitePages | None) -> dict:
    """The engines' own searches over discovery rows, grouped by key words; recurring ones checked against the site."""
    reported = [a for a in rows if a.get("searches") is not None]
    groups: dict[frozenset, dict] = {}
    for a in reported:
        ident = (a.get("engine"), a.get("qid"), a.get("created"))
        for q in a.get("searches") or []:
            key = _stems(q) or frozenset([q.lower()])
            g = groups.setdefault(key, {"texts": Counter(), "answers": set(), "engines": set(), "questions": set()})
            g["texts"][" ".join(q.lower().split())] += 1
            g["answers"].add(ident)
            g["engines"].add(a.get("engine", "?"))
            g["questions"].add(a.get("question") or a.get("qid", ""))
    recurring = []
    for key, g in groups.items():
        if len(g["answers"]) < RECUR_MIN:
            continue
        text = g["texts"].most_common(1)[0][0]
        row = {"search": text, "variants": len(g["texts"]), "answers": len(g["answers"]), "engines": sorted(g["engines"]),
               "questions": sorted(g["questions"])[:5]}
        row.update(pages.answer(text) if pages is not None else {"verdict": "unknown", "page": "", "impressions": None,
                                                                 "why": "not judged"})
        recurring.append(row)
    recurring.sort(key=lambda r: (r["verdict"] != "gap", -(r["impressions"] or 0), -r["answers"], r["search"]))
    not_reported = sorted({a.get("engine", "?") for a in rows if a.get("searches") is None})
    return {"scope": SCOPE, "answers_with_searches": len(reported), "searches": sum(len(a.get("searches") or []) for a in reported),
            "distinct": len(groups), "recurring": recurring[:MAX_FANOUT], "gaps": sum(1 for r in recurring if r["verdict"] == "gap"),
            "engines_not_reporting": not_reported}


def panel_candidates(site: Site, limit: int = 2) -> list[dict]:
    """Fan-out gaps as panel-refresh candidates ({"query", "impressions", "source"}), most demand first: three words
    at least, like the Search Console candidates. Proposals only: the panel changes on the owner's approval."""
    doc = load(site.domain)
    out = []
    for r in ((doc.get("fanout") or {}).get("recurring") or []):
        if r.get("verdict") != "gap" or len(str(r.get("search", "")).split()) < 3:
            continue
        out.append({"query": r["search"], "impressions": r.get("impressions") or 0,
                    "source": f"AI fan-out search, {r['answers']} answers ({', '.join(r['engines'])})"})
    return out[:limit]


def annotate_briefs(site: Site, briefs: list[dict], limit: int = 3) -> int:
    """Mark demand briefs whose topic the engines' own recurring searches ask too (`ai_fanout`): evidence on a brief
    Search Console demand already raised, never a brief of its own (a fan-out search has no measured demand). Returns
    how many briefs were marked."""
    rec = [r for r in ((load(site.domain).get("fanout") or {}).get("recurring") or []) if r.get("search")]
    n = 0
    for b in briefs if rec else []:
        stems = [frozenset(b.get("stems") or [])] + [_stems(q.get("query", "")) for q in b.get("queries") or []]
        hits = [{"search": r["search"], "answers": r.get("answers", 0), "engines": r.get("engines") or []}
                for r in rec if any(s and _matches(s, _stems(r["search"])) for s in stems)]
        if hits:
            b["ai_fanout"] = hits[:limit]
            n += 1
    return n


# ---------------- open questions ----------------

def latest(rows: list[dict]) -> dict[tuple[str, str], dict]:
    out: dict[tuple[str, str], dict] = {}
    for a in rows:
        k = (a.get("qid", ""), a.get("engine", ""))
        if k not in out or a.get("created", "") > out[k].get("created", ""):
            out[k] = a
    return out


def open_questions(rows: list[dict], pages: SitePages | None, reg: dict) -> list[dict]:
    """Discovery questions where, in the latest answer of every engine, no site is recommended, or only forums and
    aggregators are."""
    by_q: dict[str, list[dict]] = defaultdict(list)
    for a in latest(rows).values():
        by_q[a.get("qid", "")].append(a)
    sources = {q.get("id"): str(q.get("source") or "") for q in reg.get("questions") or [] if isinstance(q, dict)}
    out = []
    for qid, answers in by_q.items():
        if any(a.get("recommended") for a in answers):
            continue
        named = [(p.get("host") or p.get("label", ""), p.get("kind")) for a in answers for p in a.get("put_forward") or []
                 if p.get("kind")]
        if named and not all(k in answer_text.AGGREGATORS for _, k in named):
            continue
        why = "no site recommended" if not named else "only forums/aggregators: " + ", ".join(sorted({h for h, _ in named}))
        imp, matched = pages.demand(answers[0].get("question", "")) if pages is not None else (None, [])
        basis = "Search Console queries" if imp is not None else ""
        if imp is None:
            m = re.match(r"search: (\d+) impressions", sources.get(qid, ""))
            if m:
                imp, basis = float(m.group(1)), "impressions when the question joined the panel"
        cited = Counter(host_of(c["url"]) for a in answers for c in a.get("citations") or [] if c.get("url"))
        out.append({"qid": qid, "question": answers[0].get("question", ""), "monitor": answers[0].get("monitor", ""),
                    "engines": sorted(a.get("engine", "") for a in answers), "why": why, "impressions": imp,
                    "demand_basis": basis, "matched_queries": matched, "cited": [h for h, _ in cited.most_common(5)],
                    "date": max(a.get("created", "")[:10] for a in answers)})
    out.sort(key=lambda r: (r["impressions"] is None, -(r["impressions"] or 0), -len(r["engines"]), r["question"]))
    return out[:MAX_OPEN]


# ---------------- brand accuracy ----------------

def accuracy(rows: list[dict], site: Site, canon: dict) -> dict:
    """Contradictions of the canonical record in brand answers, each once per (field, what was said)."""
    if not canon:
        return {"compared": False, "note": "no entity block in sites.yaml: no canonical facts, nothing compared", "flags": []}
    brand = brand_pattern(site)
    flags: dict[tuple[str, str], dict] = {}
    checked = 0
    for a in sorted(latest(rows).values(), key=lambda a: a.get("created", ""), reverse=True):
        checked += 1
        for c in answer_text.contradictions(a, site, canon, brand):
            src = answer_text.claim_sources(a, c["start"], c["end"])
            k = (c["field"], c["said"].lower())
            f = flags.setdefault(k, {"field": c["field"], "said": c["said"], "canonical": c["canonical"], "claim": c["claim"],
                                     "engines": [], "questions": [], "date": a.get("created", "")[:10],
                                     "sources": src["urls"], "basis": src["basis"], "observation": OBSERVATION})
            if a.get("engine") not in f["engines"]:
                f["engines"].append(a.get("engine"))
            if a.get("question") not in f["questions"]:
                f["questions"].append(a.get("question"))
    return {"compared": True, "answers": checked, "canonical": canon, "flags": list(flags.values())}


def action_key(domain: str, flag: dict) -> str:
    return f"answer accuracy {domain} {flag['field']} {re.sub(r'[^a-z0-9]+', ' ', flag['said'].lower()).strip()}"


def action_text(flag: dict) -> str:
    return (f'trace and correct the source: AI answers (API) say {flag["field"].replace("_", " ")} is "{flag["said"][:60]}", '
            f'the canonical record says "{flag["canonical"][:60]}"')


# ---------------- the run ----------------

def run(ctx: Ctx, site: Site) -> dict:
    day = ctx.day
    comps = competitor_names(site)
    rows = window_rows(site, day, comps)
    if not rows:
        store.log_run("answer-intel", site.domain, "no fresh answers in 28 days: nothing to read", day)
        return {"skipped": "no fresh answers"}
    disc = [a for a in rows if a.get("monitor") in DISCOVERY]
    brand_rows = [a for a in rows if a.get("monitor") == "brand"]
    from .entity import canonical
    from .panel import load_registry
    pages = SitePages(site) if disc else None
    sov = share_of_voice(disc, site, competitor_hosts(comps))
    fan = fanout(disc, pages)
    opens = open_questions(disc, pages, load_registry(site))
    acc = accuracy(brand_rows, site, canonical(site))
    start = day - timedelta(days=WINDOW_DAYS - 1)
    doc = {"updated": str(day), "window": {"start": str(start), "end": str(day), "days": WINDOW_DAYS},
           "observation": OBSERVATION, "scope": SCOPE, "answers": {"fresh": len(rows), "discovery": len(disc), "brand": len(brand_rows)},
           "visibility": visibility(disc), "share_of_voice": sov, "fanout": fan, "open_questions": opens, "accuracy": acc}
    store.write_json(path(site.domain), doc)

    raised = 0
    for f in acc["flags"]:
        if raised >= MAX_ACTIONS:
            break
        _, created = store.add_action(site.domain, action_text(f), ACTION_SOURCE, ctx.owner, link=(f["sources"] or [site.home])[0],
                                      evidence=f'{", ".join(f["engines"])} on "{f["questions"][0][:80]}": "{f["claim"][:160]}" · '
                                               f'likely source ({f["basis"]}): {", ".join(f["sources"][:3]) or "none cited"} · {OBSERVATION}',
                                      impact=15.0, when=day, key=action_key(site.domain, f))
        raised += created

    o = sov["overall"]
    own = o["platforms"]["own"]
    md = [f"# AI-answer intelligence — {site.domain} — {day}", "", f"_{OBSERVATION}._", "",
          f"Window {start}..{day}: {len(rows)} fresh answers ({len(disc)} discovery, {len(brand_rows)} brand). "
          f"Share of voice, visibility, fan-out and open questions: {SCOPE}.", "",
          "## Share of voice (discovery questions, 28 days)", "",
          f"{o['citations']} citations in {o['answers']} answers; own site {own['citations']} citations "
          f"({(own['share'] or 0):.0%}), in {own['answers']} answers.", "",
          "| domain | kind | citations | share | answers |", "|---|---|---|---|---|"]
    md += [f"| {d['domain']} | {d['kind']} | {d['citations']} | {(d['share'] or 0):.1%} | {d['answers']} |" for d in o["domains"][:15]]
    md += ["", "Platforms: " + ", ".join(f"{k} {v['citations']}" for k, v in o["platforms"].items() if v["citations"]), "",
           "## Open questions (no site recommended, or only forums/aggregators)", ""]
    md += [f"- {q['question']} · {q['why']} · {', '.join(q['engines'])} · demand: "
           f"{'unknown' if q['impressions'] is None else str(int(q['impressions'])) + ' impr. (est., ' + q['demand_basis'] + ')'}"
           for q in opens] or ["- none"]
    md += ["", "## Fan-out searches with no page that answers them", "",
           f"{fan['answers_with_searches']} answers reported {fan['searches']} searches; engines that report none: "
           f"{', '.join(fan['engines_not_reporting']) or 'none'}.", ""]
    md += [f"- \"{r['search']}\" · {r['answers']} answers ({', '.join(r['engines'])}) · {r['why']}"
           + (f" · {int(r['impressions'])} matched Search Console impr." if r.get("impressions") else "")
           for r in fan["recurring"] if r["verdict"] == "gap"] or ["- none"]
    md += ["", "## Brand-answer accuracy (brand questions)", ""]
    if not acc["compared"]:
        md.append(f"- {acc['note']}")
    else:
        md += [f"- {f['field']}: \"{f['said']}\" vs canonical \"{f['canonical']}\" · {', '.join(f['engines'])} · "
               f"likely source ({f['basis']}): {', '.join(f['sources'][:3]) or 'none cited'}" for f in acc["flags"]] or ["- no contradiction found"]
    store.write_text(store.path("reports", str(day), f"answer-intel-{site.domain}.md"), "\n".join(md) + "\n")
    store.log_run("answer-intel", site.domain, f"{len(disc)} discovery answers, own share {(own['share'] or 0):.0%}, "
                                                f"{len(opens)} open questions, {fan['gaps']} fan-out gaps, "
                                                f"{len(acc['flags'])} accuracy flags ({OBSERVATION.split(':')[0]})", day)
    return {"answers": len(rows), "discovery": len(disc), "own_share": own["share"], "open_questions": len(opens),
            "fanout_gaps": fan["gaps"], "accuracy_flags": len(acc["flags"]), "actions_new": raised, "observation": OBSERVATION}
