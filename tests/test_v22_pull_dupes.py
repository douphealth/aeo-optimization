"""v22 P1-D (C32.D): no repeated Search Console work inside one run. The property list is read once per session,
not once per site step; publish-index does not inspect a URL the morning pull already inspected on or after the day
it fell due (it takes the stored answer)."""
from datetime import date

from aeo import searchdata, store
from aeo.config import Site
from aeo.modules import publish_index


class Sess:
    def __init__(self):
        self.gets = 0

    def get(self, url, timeout=None):
        self.gets += 1

        class R:
            def raise_for_status(self):
                pass

            def json(self):
                return {"siteEntry": [{"siteUrl": "sc-domain:a.com", "permissionLevel": "siteOwner"},
                                      {"siteUrl": "sc-domain:b.com", "permissionLevel": "siteOwner"}]}
        return R()


def test_the_property_list_is_read_once_per_session():
    s = Sess()
    for d in ("a.com", "a.com", "b.com", "a.com", "c.com"):
        searchdata.gsc_property(s, Site(domain=d))
    assert s.gets == 1
    assert searchdata.gsc_property(s, Site(domain="b.com")) == "sc-domain:b.com"
    assert searchdata.gsc_property(s, Site(domain="c.com")) is None
    assert searchdata.gsc_property(Sess(), Site(domain="a.com")) == "sc-domain:a.com"   # a new session reads again


def test_publish_index_takes_the_pulls_answer_for_a_url_inspected_after_it_fell_due(monkeypatch, tmp_path):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    f = searchdata.folder("a.com")
    f.mkdir(parents=True, exist_ok=True)
    searchdata._write_csv(f / "gsc_index.csv", searchdata.INDEX_FIELDS, [
        {"url": "https://a.com/x/", "inspected": "2026-12-13", "verdict": "PASS", "coverage": "Submitted and indexed"},
        {"url": "https://a.com/y/", "inspected": "2026-12-13", "verdict": "NEUTRAL", "coverage": "Crawled - currently not indexed"},
        {"url": "https://a.com/z/", "inspected": "2026-12-10", "verdict": "PASS", "coverage": "Submitted and indexed"}])
    queue = {"https://a.com/x/": "2026-12-12", "https://a.com/y": "2026-12-13", "https://a.com/z/": "2026-12-11"}
    got = publish_index.already_inspected("a.com", list(queue), queue)
    assert got == {"https://a.com/x/": "indexed", "https://a.com/y": "Crawled - currently not indexed"}
