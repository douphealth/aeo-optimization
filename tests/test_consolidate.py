"""Merging (auto_fix consolidate): clusters from the corpus, the keeper by evidence, the weak-page exclusions, which
sections move and where, the helper's redirect map (version 4), the live writes with their checks and undo, a stopped
run settled, `aeo unmerge`, and the fixer's link pass following the new 301. No network: WordPress, the helper and
the live pages are one fake site."""
from __future__ import annotations

import csv
import re
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

from aeo import cli, control, corpus, store
from aeo.config import Config, Site, exact_key, norm_url
from aeo.http import Fetched
from aeo import searchdata
from aeo.modules import Ctx, fixer, prune
from aeo.modules import consolidate as C

ROOT = Path(__file__).resolve().parents[1]
DAY = date(2026, 12, 8)
DOM = "x.com"


def _u(slug: str) -> str:
    return f"https://{DOM}/{slug}/"


def _ctx(fixes=(C.KIND,)) -> Ctx:
    return Ctx(cfg=Config(sites=[Site(domain=DOM, auto_fix=list(fixes))]), day=DAY, drafter=None, log=lambda *a: None,
               deliver=False)


def _run(fixes=(C.KIND,), apply=True) -> dict:
    ctx = _ctx(fixes)
    return C.run(ctx, ctx.cfg.sites[0], apply=apply)


# ---------------- content ----------------

def gb_h2(t: str) -> str:
    return f'<!-- wp:heading -->\n<h2 class="wp-block-heading">{t}</h2>\n<!-- /wp:heading -->'


def gb_p(t: str) -> str:
    return f"<!-- wp:paragraph -->\n<p>{t}</p>\n<!-- /wp:paragraph -->"


def gb(*parts: str) -> str:
    return "\n\n".join(parts)


LOREM = ("Monstera plants grow best when their roots have room, the soil drains fast and the pot has holes; "
         "check the roots every spring and move the plant one size up when they circle the bottom of the pot.")
KEEPER_RAW = gb(gb_p("Monstera care starts with light and water."), gb_h2("Watering a monstera"), gb_p(LOREM),
                gb_h2("Light for monstera plants"), gb_p("Bright indirect light keeps the leaves split and green."),
                gb_h2("Conclusion"), gb_p("Water less, give light, and the monstera thrives."),
                '<!-- wp:paragraph -->\n<p>Buy the <a href="https://amzn.to/abc" rel="sponsored">best pot</a>.</p>\n<!-- /wp:paragraph -->')
REPOT = ("Repotting a monstera takes ten minutes: water the day before, lift the plant out, loosen the outer roots, set it "
         "in fresh chunky mix two inches wider than the old pot, and keep it out of direct sun for a week afterwards.")
PESTS = ("Thrips and spider mites are the pests that find a monstera most often indoors; wipe both sides of every leaf "
         "with a damp cloth each week and rinse the plant in the shower when you see fine webbing under the leaves.")
WEAK_RAW = gb(gb_p("A short intro."), gb_h2("Watering your monstera"), gb_p(LOREM),
              gb_h2("Repotting a monstera"), gb_p(REPOT),
              '<!-- wp:image -->\n<figure class="wp-block-image"><img src="https://x.com/a.jpg" alt=""/></figure>\n<!-- /wp:image -->',
              gb_p('Get the pot <a href="https://amzn.to/xyz">on Amazon</a> today.'),
              gb_p("[product_box id=3] Our pick for the job."),
              gb_p("I made $4,500 last month from this exact monstera method. Fresh mix keeps the roots healthy for years."),
              '<!-- wp:list -->\n<ul class="wp-block-list"><!-- wp:list-item -->\n<li>Water the day before</li>\n'
              '<!-- /wp:list-item --><!-- wp:list-item -->\n<li>Loosen the outer <a href="https://x.com/monstera-care/">roots</a></li>\n'
              '<!-- /wp:list-item --></ul>\n<!-- /wp:list -->',
              gb_h2("Common monstera pests"), gb_p(PESTS),
              gb_h2("FAQ"), gb_p("Is a monstera toxic? Yes, to cats and dogs, so keep it out of reach of pets in the house."))


def test_prepare_moves_only_missing_prose_sections_before_the_closing_run():
    prep = C.prepare(KEEPER_RAW, WEAK_RAW, _u("monstera-care"), _u("monstera-tips"))
    moved = [m["heading"] for m in prep["moved"]]
    assert moved == ["Repotting a monstera", "Common monstera pests"]
    skipped = {s["heading"]: s["why"] for s in prep["skipped"]}
    assert "heading on it" in skipped["Watering your monstera"] and "closing" in skipped["FAQ"]
    ins, new = prep["inserted"], prep["content"]
    assert prep["insert_before"] == "Conclusion" and new.index("Repotting a monstera") < new.index(">Conclusion<")
    assert new.index("Light for monstera plants") < new.index("Repotting a monstera")
    assert new.replace(ins, "", 1) == KEEPER_RAW                      # exactly one insertion, nothing else changed
    # never images, affiliate links, shortcodes, or a first-person money claim; the rest of the claim's text stays
    for bad in ("<img", "amzn.to", "product_box", "$4,500", "I made"):
        assert bad not in ins
    assert "Fresh mix keeps the roots healthy for years." in ins
    # Gutenberg blocks, every one marked; a list keeps its items; a link to the keeper itself is unwrapped
    assert ins.count('<!-- wp:heading {"className":"aeo-merged"} -->') == 2 and '<!-- wp:list {"className":"aeo-merged"} -->' in ins
    assert "<li>Water the day before</li>" in ins and "<li>Loosen the outer roots</li>" in ins
    assert 'href="https://x.com/monstera-care/"' not in ins
    left = prep["moved"][0]["left_out"]
    assert {"figure", "product, affiliate or callout box", "shortcode"} <= set(left) and prep["moved"][0]["claims_dropped"] == 1
    assert prep["words"] <= C.WORDS_CAP


def test_prepare_leaves_author_bios_and_numbered_list_items():
    weak = gb(gb_h2("Meet Sarah Yip"), gb_p(REPOT), gb_h2("2. Oatmeal"), gb_p(PESTS), gb_h2("Repotting a monstera"), gb_p(REPOT))
    prep = C.prepare(KEEPER_RAW, weak, _u("monstera-care"), _u("monstera-tips"))
    assert [m["heading"] for m in prep["moved"]] == ["Repotting a monstera"]
    why = {x["heading"]: x["why"] for x in prep["skipped"]}
    assert "boilerplate" in why["Meet Sarah Yip"] and "numbered item" in why["2. Oatmeal"]


def test_prepare_caps_words_and_needs_a_safe_place():
    long = gb(gb_h2("Repotting a monstera"), *([gb_p(REPOT)] * 20), gb_h2("Common monstera pests"), gb_p(PESTS))
    prep = C.prepare(KEEPER_RAW, long, _u("monstera-care"), _u("monstera-tips"))
    assert [m["heading"] for m in prep["moved"]] == ["Common monstera pests"]
    assert any("cap" in s["why"] for s in prep["skipped"])
    flat = C.prepare(gb_p("No headings at all here."), WEAK_RAW, _u("a"), _u("b"))
    assert flat["content"] is None and "no top-level H2" in flat["why"]
    covered = C.prepare(KEEPER_RAW, gb(gb_h2("Watering"), gb_p(LOREM)), _u("a"), _u("b"))
    assert covered["content"] is None and "redirect only" in covered["why"]
    # an H2 inside a group block starts no section; classic content gets plain marked elements
    grouped = '<!-- wp:group --><div class="wp-block-group">' + gb_h2("Repotting a monstera") + gb_p(REPOT) + "</div><!-- /wp:group -->"
    assert C.top_sections(grouped) == []
    classic = "<p>Intro.</p>\n<h2>Watering</h2>\n<p>Water.</p>\n<h2>Conclusion</h2>\n<p>Done.</p>"
    cp = C.prepare(classic, WEAK_RAW, _u("a"), _u("b"))
    assert '<h2 class="aeo-merged">Repotting a monstera</h2>' in cp["inserted"] and "<!-- wp:" not in cp["inserted"]


def test_traffic_rule_and_ymyl_review():
    z = {"google_clicks": 0, "google_clicks_16m": 0, "google_impressions": 3, "bing_clicks": 0, "ga4_visits_90d": 0, "ai_referrals": 0}
    k = {**z, "google_clicks": 60, "google_clicks_16m": 60, "ga4_visits_90d": 200}
    assert C.traffic_rule(z, k, None) == ("no traffic", "")
    small = {**z, "google_clicks": 4, "google_clicks_16m": 4, "ga4_visits_90d": 10}
    assert C.traffic_rule(small, k, 0.8)[0].startswith("small traffic")
    assert "overlap" in C.traffic_rule(small, k, 0.2)[1] and "no query data" in C.traffic_rule(small, k, None)[1]
    assert "5x" in C.traffic_rule(small, {**k, "google_clicks": 12, "google_clicks_16m": 12}, 0.9)[1]
    assert C.traffic_rule({**z, "google_clicks": 40, "google_clicks_16m": 40}, k, 1.0)[1] == "meaningful traffic"
    assert C.traffic_rule({**z, "ai_referrals": 1}, k, 1.0)[1] == "AI referrals"
    assert C.ymyl_review("Best Joint Supplements for Dogs (2025 Review)") and not C.ymyl_review("How to repot a monstera")
    assert C.same_product("Zesty Paws Joint Supplement Review", "Zesty Paws joint supplement: our full test", []) >= C.YMYL_SAME
    assert C.same_product("Zesty Paws Joint Supplement Review", "Best dog beds", ["Orthopedic beds"]) < C.YMYL_SAME
    assert C.product_review("Suunto Race 2 Review: AMOLED, Maps & 55-Hour GPS Battery")
    assert C.same_product("Suunto Race 2 Review: AMOLED, Maps & 55-Hour GPS Battery",
                          "Amazfit Balance 2 Review: Battery, GPS, & Maps Guide (2026)", []) < C.YMYL_SAME
    assert C.different_items("Life Path 6: Meaning, Strengths", "Numerology Number 2: Meaning, Strengths")
    assert not C.different_items("Top 10 Running Shoes 2026", "50 Running Shoe Ideas (2026)")
    assert not C.different_items("Life Path 6 meaning", "Life Path 6 in love")
    assert C.different_items("Angel Number 1122: Hidden Meanings", "Angel Number 1212: Spiritual Meaning")
    assert not C.different_items("Best Shoes of 2026", "Running shoes 2025 picks")
    assert not C.same_subject({"title": "Kinsta WordPress Hosting Review (2026)"}, {"title": "WPX Hosting Review (2026)"})
    assert C.same_subject({"title": "Zesty Paws Joint Supplement Review"}, {"title": "Zesty Paws joint supplement: our test"})


# ---------------- a site on disk: data, corpus, evidence ----------------

def _csv(name: str, fields: list[str], rows) -> None:
    p = searchdata.folder(DOM) / name
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)


TOPIC = ("monstera care watering light soil repotting roots pot drainage humidity leaves split aerial roots "
         "fertilizer spring growth indoor plant")


def _post(pid: int, slug: str, title: str, heads=(), extra="", **kw) -> dict:
    return {"id": pid, "slug": slug, "link": _u(slug), "title": title, "heads": list(heads), "status": "publish",
            "paras": [f"{TOPIC} {extra}"] * 3, "date_gmt": "2025-01-10T00:00:00", "modified_gmt": "2025-06-01T00:00:00", **kw}


def _home(tmp_path, monkeypatch, posts: list[dict], share=0.2, weekly=(), ga4=(), queries=(), audit_extra=None, triage=(),
          links=()):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    store.write_json(store.data("indexation", f"{DOM}.json"), {"rate": share, "total": 100, "pages": []})
    audit = {}
    for p in posts:
        audit[norm_url(p["link"])] = {"url": p["link"], "status": 200, "words": 400, "published": "2025-01-10",
                                      "modified": "2025-06-01", "inlinks": 1, "links": [], "affiliate_links": 0,
                                      **((audit_extra or {}).get(p["slug"]) or {})}
    store.write_rows(store.data("audit", f"{DOM}.json"), audit)
    meta = {"ga4_properties": {"1": {"status": "ok", "history": {"start": "2025-11-10", "end": str(DAY - timedelta(days=1))}}},
            "page_daily": {"source": "api", "start": "2026-08-08", "end": str(DAY)},
            "history_16m": {"source": "api", "start": "2025-08-04", "end": "2026-12-02", "page_weeks": True},
            "bing": {"source": "api", "pulled": str(DAY), "pages_all_start": "2026-06-01", "pages_all_end": "2026-12-03", "pages_all_weeks": 27,
                     "links_day": str(DAY - timedelta(days=2)), "links_complete": True, "links_pages": 1},
            "ga4_pages_90d": {"complete": True, "start": str(DAY - timedelta(days=90)), "end": str(DAY - timedelta(days=1)),
                              "properties": ["1"], "failed": []}}
    store.write_json(searchdata.folder(DOM) / "meta.json", meta)
    _csv("bing_pages_all.csv", ["page", "clicks", "impressions"], [])
    _csv("bing_links.csv", ["url", "count"], list(links))
    _csv("gsc_page_weekly_16m.csv", ["page", "week_start", "clicks", "impressions", "position"], list(weekly))
    _csv("gsc_page_daily.csv", ["date", "page", "clicks", "impressions", "position"], [])
    _csv("ga4_pages_90d.csv", ["page", "sessions", "views"], list(ga4))
    _csv("ai_referrals_history.csv", ["date", "property", "source", "landing", "channel", "sessions", "new_users", "key_events"], [])
    _csv("gsc_queries.csv", ["page", "query", "clicks", "impressions", "position"], list(queries))
    p = store.data("triage", f"{DOM}.csv")
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["url", "noindex", "indexed", "triage_classification"])
        w.writeheader()
        w.writerows(triage)
    corpus.save(DOM, {"version": corpus.VERSION, "domain": DOM, "full_sync": "2026-12-08T05:00:00+00:00",
                      "posts": {f"posts:{p['id']}": {"kind": "posts", "id": p["id"], "link": p["link"], "title": p["title"],
                                                     "modified": p["modified_gmt"], "modified_gmt": p["modified_gmt"],
                                                     "paras": p["paras"], "heads": p["heads"], "links": p.get("links", [])}
                                for p in posts}})


def _clicks(slug, n):
    return {"page": _u(slug), "week_start": "2026-03-02", "clicks": n, "impressions": n * 10, "position": 8}


def _by(p, url) -> dict:
    return next(w for c in p["clusters"] for w in c["weak"] if w["url"] == url)


def test_plan_finds_the_cluster_and_keeps_the_page_with_the_evidence(tmp_path, monkeypatch):
    posts = [_post(1, "monstera-care", "Monstera care guide", ["Watering", "Light"]),
             _post(2, "monstera-care-tips", "Monstera care tips", ["Watering", "Repotting"]),
             _post(3, "monstera-watering", "Monstera care: watering", ["How often"]),
             _post(4, "monstera-hot", "Monstera care for beginners", ["Basics"]),
             _post(5, "snake-plant", "Snake plant propagation", ["Cuttings"], extra="")]
    posts[4]["paras"] = ["Snake plant sansevieria propagation leaf cuttings rhizome division water rooting sand"] * 3
    _home(tmp_path, monkeypatch, posts, weekly=[_clicks("monstera-care", 60), _clicks("monstera-watering", 3), _clicks("monstera-hot", 45)],
          ga4=[{"page": "/monstera-care/", "sessions": 300, "views": 400}, {"page": "/monstera-watering/", "sessions": 4, "views": 5}],
          queries=[{"page": _u("monstera-watering"), "query": "how often water monstera"},
                   {"page": _u("monstera-care"), "query": "how often water monstera"},
                   {"page": _u("monstera-care"), "query": "monstera care"}])
    p = C.plan(Site(domain=DOM), DAY, nav_html="<html><body><nav></nav></body></html>")
    assert not p["blockers"] and len(p["clusters"]) == 1
    cl = p["clusters"][0]
    assert cl["keeper"] == _u("monstera-care") and cl["keeper_evidence"]["google_clicks_16m"] == 60
    assert {w["url"] for w in cl["weak"]} == {_u("monstera-care-tips"), _u("monstera-watering"), _u("monstera-hot")}
    assert _by(p, _u("monstera-care-tips"))["rule"] == "no traffic"
    assert _by(p, _u("monstera-watering"))["rule"].startswith("small traffic") and _by(p, _u("monstera-watering"))["query_share"] == 1.0
    assert _by(p, _u("monstera-hot"))["why"] == "meaningful traffic"
    assert [m["weak"] for m in p["merges"]] == [_u("monstera-care-tips"), _u("monstera-watering")] or \
        {m["weak"] for m in p["merges"]} == {_u("monstera-care-tips"), _u("monstera-watering")}
    m = p["merges"][0]
    assert m["evidence"]["keeper"]["ga4_visits_90d"] == 700 and m["similarity"]["cosine"] >= C.SIM_MIN
    assert all(a["action_type"] == "redirect" for a in C.action_plan(Site(domain=DOM), DAY, p["merges"]))
    assert prune.validate(C.action_plan(Site(domain=DOM), DAY, p["merges"])).get("status") != "blocked"


@pytest.mark.parametrize("change, why", [
    ({"audit": {"monstera-care-tips": {"published": str(DAY - timedelta(days=60))}}}, "published within"),
    ({"modified": str(DAY - timedelta(days=20)) + "T09:00:00"}, "owner edit"),
    ({"nav": True}, "in the navigation"),
    ({"audit": {"monstera-care-tips": {"affiliate_links": 3}}}, "affiliate links (commercial value)"),
    ({"title": "Best Monstera Care Supplements Review"}, None),      # a review of another product: no cluster at all
    ({"triage": [{"url": _u("monstera-care-tips"), "noindex": "yes"}]}, "noindex"),
])
def test_a_weak_page_is_left_when_any_exclusion_holds(tmp_path, monkeypatch, change, why):
    posts = [_post(1, "monstera-care", "Monstera care guide", ["Watering"]),
             _post(2, "monstera-care-tips", change.get("title", "Monstera care tips"), ["Repotting"])]
    if "modified" in change:
        posts[1]["modified_gmt"] = change["modified"]
    _home(tmp_path, monkeypatch, posts, weekly=[_clicks("monstera-care", 60)], audit_extra=change.get("audit"),
          triage=change.get("triage", ()))
    nav = f'<a href="{_u("monstera-care-tips")}">x</a>' if change.get("nav") else ""
    p = C.plan(Site(domain=DOM), DAY, nav_html=f"<html><body><nav>{nav}</nav></body></html>")
    if why is None:
        assert p["merges"] == [] and p["clusters"] == []
    else:
        assert p["merges"] == [] and why in _by(p, _u("monstera-care-tips"))["why"]


def test_trust_pages_and_sites_over_half_indexed_are_never_merged(tmp_path, monkeypatch):
    posts = [_post(1, "monstera-care", "Monstera care guide"), _post(2, "about", "Monstera care tips")]
    _home(tmp_path, monkeypatch, posts, weekly=[_clicks("monstera-care", 60)])
    assert C.plan(Site(domain=DOM), DAY, nav_html="<nav></nav>")["clusters"] == []
    _home(tmp_path, monkeypatch, [_post(1, "a", "Monstera care guide"), _post(2, "b", "Monstera care tips")], share=0.6)
    assert "60%" in C.plan(Site(domain=DOM), DAY)["blockers"][0]


# ---------------- the live site: WordPress, the helper, the pages ----------------

class Resp:
    def __init__(self, status, data=None):
        self.status_code, self._data = status, data

    def json(self):
        return self._data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class FakeSite:
    """WordPress posts, the helper's redirect map (served only on a 404, as the PHP does), and the live pages."""

    def __init__(self, posts: dict, version=4):
        self.posts, self.version, self.map, self.calls = posts, version, {}, []
        self.root = f"https://{DOM}/wp-json"
        self.base = f"{self.root}/wp/v2"
        self.session = SimpleNamespace(get=self._get, post=self._post, delete=self._delete)
        self.last_modified = None
        self.broken: set[str] = set()     # "status", "restore", "redirect", "serve", "keeper_live"

    def helper(self):
        feats = {"keep_modified", "seo_meta", "robots"} | ({"redirects"} if self.version >= 4 else set())
        return {"version": self.version, "features": frozenset(feats), "seo_plugin": "yoast"}

    def _post_of(self, url, published=True):
        for pid, p in self.posts.items():
            if norm_url(p["link"]) == norm_url(url) and (p["status"] == "publish" or not published):
                return pid, p
        return None, None

    def _as(self, pid, p):
        return {"kind": "posts", "id": pid, "link": p["link"], "modified": p["modified_gmt"], "modified_gmt": p["modified_gmt"],
                "title": p["title"], "raw": p["raw"]}

    def find(self, url, html=None):
        pid, p = self._post_of(url)
        return self._as(pid, p) if p else None

    def get(self, kind, pid):
        p = self.posts.get(pid)
        return self._as(pid, p) if p and p["status"] == "publish" else None

    def post_state(self, kind, pid):
        p = self.posts.get(pid)
        return {"kind": kind, "id": pid, "status": p["status"], "slug": p["slug"],
                "link": p["link"] if p["status"] == "publish" else f"https://{DOM}/?p={pid}", "modified": p["modified_gmt"]} if p else None

    def set_status(self, kind, pid, status, slug=None, url=None):
        self.calls.append(("status", pid, status))
        if "status" in self.broken or (status == "publish" and "restore" in self.broken):
            raise RuntimeError("HTTP 500")
        self.posts[pid]["status"] = status
        if slug:
            self.posts[pid]["slug"] = slug
        return status

    def save(self, kind, pid, content, keep_modified=False):
        self.calls.append(("save", pid))
        self.posts[pid]["raw"] = content
        self.posts[pid]["modified_gmt"] = "2026-12-08T10:00:00"
        self.last_modified = "2026-12-08T12:00:00"
        return content

    def _get(self, url, params=None, timeout=None):
        if url.endswith("/aeo/v1/redirects"):
            return Resp(200, {"redirects": [{"path": k, "post_id": v} for k, v in self.map.items()]})
        if url.endswith("/revisions"):
            return Resp(200, [])
        if url == f"{self.root}/":
            return Resp(200, {"namespaces": ["wp/v2", "aeo/v1"]})
        pid = int(url.rsplit("/", 1)[1])
        p = self.posts[pid]
        return Resp(200, {"id": pid, "status": p["status"], "slug": p["slug"], "link": self.post_state("posts", pid)["link"],
                          "date_gmt": p["date_gmt"], "modified_gmt": p["modified_gmt"]})

    def _post(self, url, json=None, params=None, timeout=None):
        assert url.endswith("/aeo/v1/redirects")
        self.calls.append(("redirect+", json["path"]))
        if "redirect" in self.broken:
            return Resp(500, {"code": "x"})
        key = json["path"].rstrip("/").lower()
        self.map[key] = json["post_id"]
        return Resp(200, {"path": key, "post_id": json["post_id"]})

    def _delete(self, url, params=None, timeout=None):
        self.calls.append(("redirect-", params["path"]))
        self.map.pop(params["path"].rstrip("/").lower(), None)
        return Resp(200, {"removed": True})

    # the live pages, as Googlebot sees them past page caches
    def fetch(self, url, follow=True):
        url = fixer.unbusted(url)
        pid, p = self._post_of(url)
        if p:
            heads = "".join(f"<h2>{h}</h2>" for h in re.findall(r"<h2[^>]*>(.*?)</h2>", p["raw"]))
            if "keeper_live" in self.broken and pid == 1:
                heads = ""
            return Fetched(url=url, status=200, final_url=url, headers={}, text=(
                f'<html><head><link rel="canonical" href="{p["link"]}"></head><body class="postid-{pid}">{heads}</body></html>'))
        key = urlsplit(url).path.rstrip("/").lower()
        if key in self.map and "serve" not in self.broken:
            tgt = self.posts[self.map[key]]
            if tgt["status"] == "publish":
                if not follow:
                    return Fetched(url=url, status=301, headers={"location": tgt["link"]})
                got = self.fetch(tgt["link"])
                got.redirects = 1
                return got
        return Fetched(url=url, status=404, headers={}, text="not found")


# v20 (C29.C): a weak post with affiliate links is never merged away, so the write path runs on one without them
WEAK_RAW_PLAIN = WEAK_RAW.replace(gb_p('Get the pot <a href="https://amzn.to/xyz">on Amazon</a> today.'), "")


def _wsite(tmp_path, monkeypatch, version=4, weak_raw=WEAK_RAW_PLAIN, *, permit_three_for_fixture=True):
    # Exercise the existing transaction/undo mechanics independently of the live hard batch cap.
    if permit_three_for_fixture:
        from aeo import limits
        monkeypatch.setattr(limits, "BATCH_REQUESTS", 3)
    posts = [_post(1, "monstera-care", "Monstera care guide", ["Watering", "Light"]),
             _post(2, "monstera-care-tips", "Monstera care tips", ["Watering", "Repotting"])]
    _home(tmp_path, monkeypatch, posts, weekly=[_clicks("monstera-care", 60)])
    site = FakeSite({1: {"link": _u("monstera-care"), "slug": "monstera-care", "status": "publish", "title": "Monstera care guide",
                         "raw": KEEPER_RAW, "date_gmt": "2024-01-10T00:00:00", "modified_gmt": "2025-06-01T00:00:00"},
                     2: {"link": _u("monstera-care-tips"), "slug": "monstera-care-tips", "status": "publish", "title": "Monstera care tips",
                         "raw": weak_raw, "date_gmt": "2025-01-10T00:00:00", "modified_gmt": "2025-06-01T00:00:00"}}, version=version)
    from aeo import wp as wpmod
    from aeo.modules import updates
    monkeypatch.setattr(wpmod, "WordPress", lambda domain: site)
    monkeypatch.setattr(wpmod, "auth_for", lambda domain: ("u", "p"))
    monkeypatch.setattr(prune, "nav_urls", lambda s, html=None: set())
    monkeypatch.setattr(updates, "evaluation_hold", lambda day, domain=None, skip=None: (False, ""))
    monkeypatch.setattr(C, "_fetch", lambda url, follow=True: site.fetch(url, follow))
    monkeypatch.setattr(C, "RECHECK_WAITS", ())
    return site


def _rec(url=_u("monstera-care-tips")) -> dict:
    return next(r for r in reversed(C.records(DOM)) if r["url"] == url)


def test_a_merge_moves_the_sections_redirects_and_drafts_then_unmerge_puts_everything_back(tmp_path, monkeypatch):
    site = _wsite(tmp_path, monkeypatch)
    out = _run()
    assert out["applied"] == 1, (out.get("reason"), out.get("results"), out.get("blockers"))
    rec = _rec()
    assert rec["result"] == "merged" and rec["keeper"]["post_id"] == 1 and rec["weak"]["post_id"] == 2
    assert [m["heading"] for m in rec["moved"]] == ["Repotting a monstera", "Common monstera pests"]
    assert site.posts[1]["raw"].count(rec["inserted"]) == 1 and site.posts[2]["status"] == "draft"
    assert site.map == {"/monstera-care-tips": 1}
    # order: keeper saved, redirect added while the post still answers, then the post drafted
    assert [c[0] for c in site.calls] == ["save", "redirect+", "status"]
    assert rec["recheck"]["old"] == "HTTP 301 to the keeper" and rec["affiliate_links"] == {"weak": 0, "keeper": 1, "moved": 0}
    for b in (rec["keeper_backup"], rec["weak_backup"]):
        assert store.path(*b.split("/")).exists()
    assert store.read_json(store.path(*rec["keeper_backup"].split("/")))["content"] == KEEPER_RAW
    assert rec["evidence"]["keeper"]["google_clicks_16m"] == 60 and rec["backlinks"] == "weak 0 (Bing inbound links, 2026-12-06); keeper 0 (Bing inbound links, 2026-12-06)"
    # the fixer holds the keeper 3 days; prune and later merges read the keeper's save as the engine's, not the owner's
    assert any(e["fix"] == "consolidate" and e["post_id"] == 1 for e in fixer.own_edits(Site(domain=DOM), DAY))
    assert C.own_saves(DOM)[norm_url(_u("monstera-care"))]
    from aeo import coord
    assert any(c["detail"] == "consolidate" and c["url"] == _u("monstera-care") for c in coord._derived(DOM))
    # undo
    back = C.unmerge(_ctx(), Site(domain=DOM), _u("monstera-care-tips"))
    assert back["result"] == "unmerged", back
    assert site.posts[2]["status"] == "publish" and site.posts[2]["slug"] == "monstera-care-tips"
    assert site.map == {} and site.posts[1]["raw"] == KEEPER_RAW
    assert [c[0] for c in site.calls[3:]] == ["save", "status", "redirect-"]    # keeper first, then post, then redirect
    assert _rec()["result"] == "unmerged" and C.unmerge(_ctx(), Site(domain=DOM), _u("monstera-care-tips"))["result"] == "absent"


def test_an_old_address_that_does_not_301_undoes_everything_in_reverse(tmp_path, monkeypatch):
    site = _wsite(tmp_path, monkeypatch)
    site.broken.add("serve")
    _run()
    rec = _rec()
    assert rec["result"] == "reverted" and "old address" in rec["detail"] and rec["undo"]["ok"]
    assert site.posts[2]["status"] == "publish" and site.map == {} and site.posts[1]["raw"] == KEEPER_RAW
    # a reverted pair waits RETRY_DAYS
    site.broken.clear()
    assert _run()["planned"] >= 1 and _rec()["result"] == "reverted"


def test_a_keeper_that_does_not_show_the_sections_is_put_back_before_any_redirect(tmp_path, monkeypatch):
    site = _wsite(tmp_path, monkeypatch)
    site.broken.add("keeper_live")
    _run()
    rec = _rec()
    assert rec["result"] in ("reverted", "skipped") and site.map == {} and site.posts[2]["status"] == "publish"
    assert site.posts[1]["raw"] == KEEPER_RAW and ("redirect+",) not in [c[:1] for c in site.calls]


def test_an_undo_that_fails_keeps_the_redirect_and_asks_the_owner(tmp_path, monkeypatch):
    site = _wsite(tmp_path, monkeypatch)
    site.broken |= {"serve", "restore"}
    _run()
    rec = _rec()
    assert rec["result"] == "restore_failed" and site.posts[2]["status"] == "draft"
    assert site.map == {"/monstera-care-tips": 1}                     # the old address keeps its 301, never a 404
    assert "kept" in rec["undo"]["redirect"] and rec["undo"]["keeper"] == "restored"
    keys = [a.get("key") for a in store.open_actions(DOM)]
    assert f"consolidate-restore-{DOM}-2" in keys


def test_no_merge_without_switch_helper_v4_or_while_paused_and_two_a_day(tmp_path, monkeypatch):
    site = _wsite(tmp_path, monkeypatch, version=3)
    out = _run()
    assert "needs helper version 4" in out["reason"] and site.calls == []
    site.version = 4
    assert "not switched on" in _run(fixes=())["reason"]
    assert _run(apply=False)["reason"] == "dry run"
    store.write_json(store.path("control", "settings.json"), {"paused": [DOM]})
    assert _run()["reason"] == "site paused" and site.calls == []
    store.write_json(store.path("control", "settings.json"), {"paused": []})
    store.write_json(store.data("consolidate", f"{DOM}.json"), [{"id": f"x{i}", "date": str(DAY), "url": _u(f"o{i}"),
                                                                 "result": "merged"} for i in range(C.CAP_PER_DAY)])
    assert "daily cap" in _run()["reason"] and site.calls == []


class Stop(BaseException):
    """A cancelled job: nothing after it runs, not even an except Exception."""


def test_a_run_stopped_mid_merge_is_settled_first_by_the_next_run(tmp_path, monkeypatch):
    site = _wsite(tmp_path, monkeypatch)
    real = C.old_live
    monkeypatch.setattr(C, "old_live", lambda old, keeper: (_ for _ in ()).throw(Stop()))
    with pytest.raises(Stop):
        _run()
    assert _rec()["result"] == "saving" and site.posts[2]["status"] == "draft"
    monkeypatch.setattr(C, "old_live", real)
    out = _run()
    assert out["settled"] == 1 and _rec()["result"] == "merged"
    # stopped again, this time with the redirect broken: the next run undoes it
    site2 = _wsite(tmp_path / "b", monkeypatch)
    monkeypatch.setattr(C, "old_live", lambda old, keeper: (_ for _ in ()).throw(Stop()))
    with pytest.raises(Stop):
        _run()
    monkeypatch.setattr(C, "old_live", real)
    site2.broken.add("serve")
    _run()
    assert _rec()["result"] == "reverted" and site2.posts[2]["status"] == "publish" and site2.map == {}
    assert site2.posts[1]["raw"] == KEEPER_RAW


def test_a_run_cut_off_inside_the_keeper_save_takes_the_landed_sections_out(tmp_path, monkeypatch):
    site = _wsite(tmp_path, monkeypatch)
    real = site.save

    def save_then_stop(kind, pid, content, keep_modified=False):
        real(kind, pid, content)          # the save lands, then the job is cancelled before anything is recorded
        raise Stop()
    site.save = save_then_stop
    with pytest.raises(Stop):
        _run()
    rec = _rec()
    assert rec["result"] == "saving" and rec["steps"] == ["keeper_save_sent"] and site.posts[1]["raw"].count(rec["inserted"]) == 1
    site.save = real
    out = _run()
    assert out["settled"] == 1 and _rec()["result"] == "reverted" and _rec()["undo"]["keeper"] == "restored"
    assert site.posts[1]["raw"] == KEEPER_RAW and site.posts[2]["status"] == "publish" and site.map == {}


def test_the_weak_posts_affiliate_links_need_a_keeper_with_its_own(tmp_path, monkeypatch):
    site = _wsite(tmp_path, monkeypatch, weak_raw=WEAK_RAW)
    site.posts[1]["raw"] = KEEPER_RAW.replace('<a href="https://amzn.to/abc" rel="sponsored">best pot</a>', "best pot")
    _run()
    rec = C.records(DOM)
    assert site.calls == [] and site.posts[2]["status"] == "publish" and not any(r.get("result") == "merged" for r in rec)


def test_v20_a_weak_post_with_affiliate_links_is_never_merged_even_into_a_keeper_with_its_own(tmp_path, monkeypatch):
    site = _wsite(tmp_path, monkeypatch, weak_raw=WEAK_RAW)      # the keeper keeps its own affiliate link
    _run()
    rec = C.records(DOM)
    assert site.calls == [] and site.posts[2]["status"] == "publish" and not any(r.get("result") == "merged" for r in rec)


# ---------------- after a merge: links follow the 301 ----------------

def test_the_link_pass_points_links_to_the_old_address_at_the_keeper(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    site = FakeSite({1: {"link": _u("monstera-care"), "slug": "monstera-care", "status": "publish", "title": "k", "raw": KEEPER_RAW,
                         "date_gmt": "", "modified_gmt": ""},
                     2: {"link": _u("monstera-care-tips"), "slug": "monstera-care-tips", "status": "draft", "title": "w", "raw": "",
                         "date_gmt": "", "modified_gmt": ""}})
    site.map["/monstera-care-tips"] = 1
    monkeypatch.setattr(fixer, "fetch_as", lambda url, crawler, head=False, follow=True, **kw: site.fetch(url, follow))
    src = {"kind": "posts", "id": 3, "link": _u("pothos"), "modified": "", "title": "Pothos",
           "raw": f'<p>See <a href="{_u("monstera-care-tips")}">monstera tips</a>.</p>'}
    corpus_ = {norm_url(_u("monstera-care")): fixer.corpus_entry({**site.find(_u("monstera-care"))}),
               norm_url(_u("pothos")): fixer.corpus_entry(src)}
    ctx = _ctx(fixes=("internal_redirect",))
    jobs, info, stats = fixer.link_pass(ctx, Site(domain=DOM), corpus_, None, ["internal_redirect"], [], sitemap=None)
    assert stats["fixable_redirects"] == 1
    job = next(j for j in jobs if j["fix"] == "internal_redirect")
    assert job["url"] == _u("pothos") and job["mapping"] == {exact_key(_u("monstera-care-tips")): _u("monstera-care")}


def test_a_merge_forgets_the_cached_answer_for_the_old_address(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    corpus.save(DOM, {"version": corpus.VERSION, "domain": DOM, "full_sync": "2026-12-08T05:00:00+00:00", "posts": {},
                      "checked": {exact_key(_u("old")): {"day": str(DAY), "status": 200}, exact_key(_u("b")): {"day": str(DAY), "status": 200}}})
    C.forget_old(Site(domain=DOM), [_u("old")])
    assert set(corpus.load(DOM)["checked"]) == {exact_key(_u("b"))}


def test_the_corpus_keeps_headings_for_the_similarity():
    s = fixer.post_summary(KEEPER_RAW, _u("monstera-care"))
    assert s["heads"] == ["Watering a monstera", "Light for monstera plants", "Conclusion"] and corpus.VERSION == 2


# ---------------- switches and the helper ----------------

def test_consolidate_is_a_switch_everywhere_and_runs_after_prune(tmp_path, monkeypatch):
    assert C.KIND in control.FIXES and control.validate("fix", f"{DOM}:{C.KIND}", "enable") is None
    api = (ROOT / "functions" / "api" / "[[path]].js").read_text(encoding="utf-8")
    app = (ROOT / "aeo" / "dashboard" / "app.js").read_text(encoding="utf-8")
    assert 'FIXES.push("consolidate");' in api and 'FIXES.push("consolidate");' in app and "FIX_LABEL.consolidate =" in app
    assert {"consolidate", "unmerge"} <= cli.WRITES and cli.PER_SITE["consolidate"] is C.run
    assert "consolidate" not in cli.PARALLEL_STEPS
    monkeypatch.setattr(store, "ROOT", tmp_path)
    cfg = Config(sites=[Site(domain=DOM, auto_fix=[prune.KIND, C.KIND])])
    steps = cli.due(DAY, "morning", cfg)
    assert steps.index("prune") < steps.index("consolidate") < steps.index("refresh") and steps.index("fix") < steps.index("consolidate")
    assert "consolidate" not in cli.due(DAY, "morning", Config(sites=[Site(domain=DOM, auto_fix=[prune.KIND])]))


def test_the_helper_serves_merged_addresses_only_on_a_404_and_only_to_a_published_post():
    php = (ROOT / "infra" / "wordpress" / "aeo-engine-helper.php").read_text(encoding="utf-8")
    assert "define('AEO_ENGINE_HELPER_VERSION', 4)" in php and "'redirects'" in php
    front = php[php.index("add_action('template_redirect'"):php.index("}, 1);")]
    assert "if (!is_404()) {" in front and "$target->post_status !== 'publish'" in front and "=== $key" in front
    assert "wp_safe_redirect($to, 301, 'AEO engine');" in front and "exit;" in front
    rest = php[php.index("register_rest_route('aeo/v1', '/redirects'"):]
    assert rest.count("'permission_callback'") == 3 and rest.count("current_user_can('edit_posts')") == 0
    assert rest.count("current_user_can('edit_others_posts')") == 3      # listing, adding, removing: editors and administrators
    assert "current_user_can('edit_post', $id)" in rest
    # an entry whose target post was deleted can still be removed
    assert "get_post((int) $map[$key]) && !current_user_can('edit_post', (int) $map[$key])" in rest
    # the old post's feed, AMP, paged and comment-paged addresses; the query string goes along
    assert "feed(/[a-z0-9_-]+)?|amp|page/\\d+|comment-page-\\d+" in front and "PHP_URL_QUERY" in front
    assert "'aeo_loop'" in rest and "count($map) >= 2000" in rest and "update_option('aeo_engine_redirects', $map, false)" in rest
    # paths only: no query, fragment, admin or API addresses
    key_fn = php[php.index("$aeo_engine_redirect_key = function"):php.index("$aeo_engine_redirect_map = function")]
    assert "wp-admin|wp-json|wp-content|wp-includes" in key_fn and "strlen($path) > 300" in key_fn and "?" not in key_fn.split("preg_match('#^/")[1].split("]")[0]
    assert C.redirect_key("https://x.com/Old-Post/") == "/old-post" and C.HELPER_MIN_VERSION == 4
