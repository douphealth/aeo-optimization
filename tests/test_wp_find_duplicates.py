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
