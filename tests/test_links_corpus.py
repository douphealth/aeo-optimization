"""Internal links: anchors cut from the target's own name, and the fixer's search of every published post."""
from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from aeo import store
from aeo.config import Config, Site, norm_url
from aeo.modules import fixer
from aeo.modules.links import anchors_for, plan
from aeo.searchdata import SearchData

DAY = date(2026, 12, 1)
SITE = Site(domain="example.com", name="E", wordpress=True)


def _anchors(title, queries=(), others=(), common=()):
    """anchors_for with `unique` = no other title holds all the phrase's words, `distinctive` = not in `common`."""
    from aeo.score import key_terms
    other_terms = [set(key_terms(t)) for t in others]
    return anchors_for({"title": title, "h1": ""}, list(queries), [],
                       distinctive=lambda t: t not in common,
                       unique=lambda ph: not any(set(key_terms(ph)) <= ts for ts in other_terms))


def test_shorter_anchors_keep_what_sets_the_page_apart():
    a = _anchors("Philodendron Pink Princess Care", others=["Philodendron Light Requirements"], common={"philodendron", "care"})
    assert a[0] == "Philodendron Pink Princess Care" and "Pink Princess" in a
    assert "Philodendron Pink" not in a and "Princess Care" not in a     # each drops a word that names it

    # "House Plants" names half the site, not the fish-tank page
    a = _anchors("House Plants in a Fish Tank", others=["Yellow House Plants", "House Plants with Purple Leaves"],
                 common={"house", "plant"})
    assert "House Plants" not in a and "Fish Tank" in a


def test_broad_queries_and_weak_phrases_never_become_anchors():
    a = _anchors("Plants That Look Like Spider Plants", queries=["spider plant", "plants that look like spider plants"],
                 others=["Spider Plant Care", "Pink Spider Plant"], common={"plant"})
    assert "spider plant" not in [x.lower() for x in a] and "plants that look like spider plants" in [x.lower() for x in a]
    a = _anchors("Do Mice Have Allergy Risks", others=["How to Get Rid of Mice"], common={"mice"})
    assert not any(x.lower() in ("mice have", "have allergy") for x in a)
    assert _anchors("2026 Guide: How Many Affiliate Programs") == []        # a title head that names nothing
    assert _anchors("Numerology 2026: Personal Empowerment") == []


def test_a_numeral_stays_with_its_name():
    a = _anchors("World War II Writing Prompts", others=["Victorian Era Writing Prompts"], common={"writing", "prompt"})
    assert "World War II" in a and "World War" not in a
    raw = "<p>Stories from the World War I trenches.</p><p>After the World War, cities rebuilt.</p>"
    new, text = fixer.insert_link(raw, "https://example.com/ww/", ["World War"])
    assert text == "World War" and "the World War I trenches" in new and '">World War</a>, cities' in new
    assert fixer.insert_link("<p>See angel number 777 today.</p>", "https://example.com/a/", ["angel number"]) is None


def test_plan_keeps_a_target_no_source_shares_words_with():
    pages = {"example.com/silver-sword": {"url": "https://example.com/silver-sword/", "status": 200, "kind": "article", "inlinks": 0,
                                          "title": "Philodendron Silver Sword Care", "h1": "", "links": []},
             "example.com/monstera": {"url": "https://example.com/monstera/", "status": 200, "kind": "article", "inlinks": 3,
                                      "title": "Monstera Watering Schedule", "h1": "", "links": []}}
    for i in range(12):   # "philodendron" and "care" are on most of this site's pages, so they name nothing
        pages[f"example.com/p{i}"] = {"url": f"https://example.com/p{i}/", "status": 200, "kind": "article", "inlinks": 2,
                                      "title": f"Philodendron Variety {i} Care", "h1": "", "links": []}
    res = plan(SITE, pages, SearchData(domain="example.com"), {}, {}, {})
    sug = next(s for s in res["suggestions"] if s["target"] == "https://example.com/silver-sword/")
    assert sug["sources"] == [] and "Silver Sword" in sug["anchors"]


# ---------------- the fixer searches every post ----------------

class FakeWP:
    features = frozenset()       # the AEO helper's features (none: saves move modified dates)

    def __init__(self, posts):
        self.posts, self.saved = posts, []

    def helper_features(self):
        return self.features

    def all_posts(self):
        yield from self.posts

    def find(self, url):
        return next((p for p in self.posts if norm_url(p["link"]) == norm_url(url)), None)

    def get(self, kind, post_id):
        return next((p for p in self.posts if p["id"] == post_id and p["kind"] == kind), None)

    def save(self, kind, post_id, content, **kw):
        self.saved.append((post_id, content))
        return content


def _post(i, path, text):
    return {"kind": "posts", "id": i, "link": f"https://example.com/{path}/", "modified": "", "raw": f"<p>{text}</p>"}


POSTS = [_post(1, "about", "We love the silver sword philodendron."),
         _post(2, "monstera", "Monstera needs bright light."),
         _post(3, "rare-varieties", "The Philodendron Silver Sword turns silver in bright light."),
         _post(4, "silver-sword", "Philodendron Silver Sword care."),
         {"kind": "pages", "id": 5, "link": "https://example.com/", "modified": "", "raw": "<p>Silver Sword on the homepage.</p>"}]


def test_site_posts_skips_the_homepage_and_pages_about_the_site():
    corpus = fixer.site_posts(FakeWP(POSTS))
    assert set(corpus) == {norm_url(p["link"]) for p in POSTS[1:4]}
    assert corpus[norm_url(POSTS[2]["link"])]["flat"] == "the philodendron silver sword turns silver in bright light."


def test_link_one_finds_a_source_the_planner_did_not_name():
    wp = FakeWP(POSTS)
    corpus = fixer.site_posts(wp)
    job = {"target": "https://example.com/silver-sword/", "anchors": ["Philodendron Silver Sword", "Silver Sword"],
           "sources": ["https://example.com/monstera/"]}
    ctx = SimpleNamespace(day=DAY)
    rec = fixer.link_one(ctx, SITE, wp, job, False, set(), corpus, rank=lambda k: 0.0)
    assert rec["result"] == "planned" and rec["url"] == "https://example.com/rare-varieties/" and rec["anchor"] == "Philodendron Silver Sword"
    assert rec["anchors_sig"] == fixer.anchors_sig(job["anchors"])

    # that post was edited this run: the target waits for the next run, it is not parked
    rec2 = fixer.link_one(ctx, SITE, wp, job, False, {norm_url("https://example.com/rare-varieties/")}, corpus, rank=lambda k: 0.0)
    assert rec2["result"] == "deferred"

    # nowhere to link from: skipped, saying how many posts were searched
    job3 = {**job, "anchors": ["Silver Sword Variegata"]}
    rec3 = fixer.link_one(ctx, SITE, wp, job3, False, set(), corpus, rank=lambda k: 0.0)
    assert rec3["result"] == "skipped" and rec3["detail"].startswith("no published post has an anchor phrase") and "3 posts searched" in rec3["detail"]


def test_a_new_wording_is_tried_at_once_after_a_skip(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    target = "https://example.com/silver-sword/"
    store.write_json(store.data("links", "example.com.json"), {"suggestions": [{"target": target, "anchors": ["Silver Sword"], "sources": []}]})
    ctx = SimpleNamespace(day=DAY)
    store.write_json(store.data("fixes", "example.com.json"), [
        {"date": str(DAY), "target": target, "fix": "internal_links", "result": "skipped", "anchors_sig": fixer.anchors_sig(["Old Wording"])}])
    assert [j["target"] for j in fixer.plan(ctx, SITE, ["internal_links"])] == [target]
    store.write_json(store.data("fixes", "example.com.json"), [
        {"date": str(DAY), "target": target, "fix": "internal_links", "result": "skipped", "anchors_sig": fixer.anchors_sig(["Silver Sword"])}])
    assert fixer.plan(ctx, SITE, ["internal_links"]) == []


def test_run_saves_into_the_found_post_with_a_backup(tmp_path, monkeypatch):
    from aeo.http import Fetched
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(fixer, "auth_for", lambda d: ("u", "p"))
    monkeypatch.setattr(fixer, "validate_plan", lambda actions: {"status": "ready"})
    monkeypatch.setattr(fixer.time, "sleep", lambda s: None)
    wp = FakeWP([dict(p) for p in POSTS])
    wp.features = frozenset({"keep_modified"})    # v25 (C36.E): without the helper a new link waits
    monkeypatch.setattr(fixer, "WordPress", lambda domain: wp)
    monkeypatch.setattr(fixer, "fetch_as", lambda url, ua: Fetched(url=url, status=200, text=wp.saved[-1][1] if wp.saved else ""))
    store.write_json(store.data("links", "example.com.json"), {"suggestions": [
        {"target": "https://example.com/silver-sword/", "anchors": ["Philodendron Silver Sword"], "sources": []}]})
    ctx = SimpleNamespace(cfg=Config(sites=[SITE], auto_fix=["internal_links"]), day=DAY, log=lambda *a: None, owner="owner")
    out = fixer.run(ctx, SITE, apply=True)
    assert out["applied"] == 1 and wp.saved[0][0] == 3
    assert 'The <a class="aeo-link" href="https://example.com/silver-sword/">Philodendron Silver Sword</a> turns' in wp.saved[0][1]
    assert fixer.read_backup(store.path("backups", "example.com", f"3-{DAY}-internal_links.html.gz")) == POSTS[2]["raw"]
    assert out["log"][0]["backup"] == f"backups/example.com/3-{DAY}-internal_links.html.gz"


def test_run_falls_back_to_the_planned_sources_when_posts_cannot_be_listed(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setattr(fixer, "auth_for", lambda d: ("u", "p"))
    monkeypatch.setattr(fixer, "validate_plan", lambda actions: {"status": "ready"})

    class Broken(FakeWP):
        def all_posts(self):
            raise RuntimeError("REST listing disabled")
            yield
    wp = Broken([dict(p) for p in POSTS])
    monkeypatch.setattr(fixer, "WordPress", lambda domain: wp)
    store.write_json(store.data("links", "example.com.json"), {"suggestions": [
        {"target": "https://example.com/silver-sword/", "anchors": ["Philodendron Silver Sword"], "sources": [{"url": "https://example.com/rare-varieties/"}]}]})
    ctx = SimpleNamespace(cfg=Config(sites=[SITE], auto_fix=["internal_links"]), day=DAY, log=lambda *a: None, owner="owner")
    out = fixer.run(ctx, SITE, apply=False)
    assert [r["result"] for r in out["log"]] == ["planned"] and out["log"][0]["url"] == "https://example.com/rare-varieties/"


@pytest.mark.parametrize("pages", [2, 1])
def test_all_posts_pages_through_the_rest_api(pages):
    from aeo.wp import WordPress

    class Resp:
        def __init__(self, code, items, total):
            self.status_code, self._items, self.headers, self.url = code, items, {"X-WP-TotalPages": str(total)}, "u"

        def json(self):
            return self._items

        def raise_for_status(self):
            pass

    def item(i, status="publish"):
        return {"id": i, "link": f"https://example.com/p{i}/", "modified": "", "status": status, "content": {"raw": f"<p>{i}</p>"}}

    calls = []

    class Session:
        headers = {}

        def get(self, url, params, timeout):
            calls.append((url.rsplit("/", 1)[-1], params["page"]))
            if url.endswith("/pages"):
                return Resp(200, [item(900)], 1)
            if params["page"] > pages:
                return Resp(400, [], pages)
            return Resp(200, [item(params["page"] * 10 + j) for j in range(2)] + [item(99, "draft")], pages)

    got = list(WordPress("example.com", session=Session()).all_posts(per_page=3))
    assert len(got) == 2 * pages + 1 and all(p["raw"].startswith("<p>") for p in got) and 99 not in [p["id"] for p in got]
    assert calls[-1] == ("pages", 1)
