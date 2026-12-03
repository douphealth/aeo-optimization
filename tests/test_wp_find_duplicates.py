"""WordPress.find with two published posts at one permalink: the copy the live page serves wins."""
from aeo.wp import WordPress

URL = "https://example.com/blog/same-slug/"


class Resp:
    def __init__(self, data, status=200):
        self._data, self.status_code, self.headers, self.text = data, status, {}, ""

    def json(self):
        return self._data


class Session:
    def __init__(self, posts):
        self.posts = posts

    def get(self, url, params=None, timeout=None):
        if url.endswith("/posts") and params and params.get("slug"):
            return Resp([p for p in self.posts if p["slug"] == params["slug"]])
        if url.endswith("/pages"):
            return Resp([])
        pid = int(url.rsplit("/", 1)[-1])
        return Resp(next(p for p in self.posts if p["id"] == pid))


def item(pid):
    return {"id": pid, "slug": "same-slug", "link": URL, "modified": "2026-12-01T00:00:00", "status": "publish",
            "content": {"raw": f"<p>{pid}</p>"}}


def wp(posts):
    w = WordPress.__new__(WordPress)
    w.base, w.session = "https://example.com/wp-json/wp/v2", Session(posts)
    w._check = lambda r: r
    return w


def page(pid):
    return f'<html><body class="post-template single postid-{pid}"></body></html>'


def test_single_match_needs_no_live_page():
    assert wp([item(1)]).find(URL, html="")["id"] == 1


def test_duplicate_permalink_picks_the_post_the_page_serves():
    assert wp([item(207940015), item(207955162)]).find(URL, html=page(207955162))["id"] == 207955162


def test_duplicate_permalink_without_a_served_id_edits_nothing():
    assert wp([item(1), item(2)]).find(URL, html="<html><body></body></html>") is None


def test_a_failing_pages_lookup_keeps_the_post_found():
    w = wp([item(5)])
    real = w.session.get

    def get(url, params=None, timeout=None):
        if url.endswith("/pages"):
            raise RuntimeError("401 on pages")
        return real(url, params, timeout)

    w.session.get = get
    assert w.find(URL, html="")["id"] == 5


def test_link_corpus_uses_the_served_copy_of_a_duplicate_address():
    from aeo.modules import fixer

    class WP:
        def all_posts(self):
            for pid in (207955162, 207940015):       # newest first, as WordPress lists them
                yield {"kind": "posts", "id": pid, "link": URL, "modified": "x", "raw": f"<p>copy {pid}</p>"}

        def find(self, url):
            return {"kind": "posts", "id": 207955162, "link": URL, "modified": "x", "raw": "<p>copy 207955162</p>"}

    corpus = fixer.site_posts(WP())
    (entry,) = corpus.values()
    assert entry["post"]["id"] == 207955162

    class Unsure(WP):
        def find(self, url):
            return None

    assert fixer.site_posts(Unsure()) == {}
