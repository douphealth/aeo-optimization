"""Minimal WordPress REST client: find a post by its public URL, read its raw content, save it.

Authentication is a WordPress Application Password in WP_AUTH_<DOMAIN>, the same secret names the
portfolio's other engines use, e.g. WP_AUTH_PLANTASTICHAVEN_COM="user:abcd efgh ijkl mnop qrst uvwx".
Never put it in sites.yaml or commit it.
"""
from __future__ import annotations

import os
import re
from urllib.parse import urlsplit

import requests

from .config import norm_url
from .http import BROWSER


class NoAccess(Exception):
    """The site refused to show or save raw post content."""


def auth_for(domain: str) -> tuple[str, str] | None:
    raw = os.environ.get("WP_AUTH_" + re.sub(r"[^A-Za-z0-9]", "_", domain).upper(), "")
    user, sep, password = raw.partition(":")
    return (user, password) if sep and user and password else None


def post_ids(html: str) -> list[tuple[str, int]]:
    """(kind, id) candidates a WordPress page names for itself: the body class, then the shortlink."""
    out: list[tuple[str, int]] = []
    body = re.search(r"<body[^>]*class=[\"']([^\"']*)", html or "", re.I)
    classes = body.group(1) if body else ""
    for kind, pat in (("posts", r"(?:^|\s)postid-(\d+)"), ("pages", r"(?:^|\s)page-id-(\d+)")):
        for m in re.finditer(pat, classes):
            out.append((kind, int(m.group(1))))
    m = re.search(r"<link[^>]+rel=[\"']shortlink[\"'][^>]+href=[\"'][^\"']*[?&](?:p|page_id)=(\d+)", html or "", re.I)
    if m:
        pid = int(m.group(1))
        out += [(k, pid) for k in ("posts", "pages") if (k, pid) not in out]
    return list(dict.fromkeys(out))


class WordPress:
    FIELDS = "id,link,modified,content,status"

    def __init__(self, domain: str, session: requests.Session | None = None):
        self.base = f"https://{domain}/wp-json/wp/v2"
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": BROWSER})
        if session is None:
            self.session.auth = auth_for(domain)

    def _check(self, resp: requests.Response) -> requests.Response:
        if resp.status_code in (401, 403):
            raise NoAccess(f"{resp.status_code} from {resp.url.split('?')[0]}")
        resp.raise_for_status()
        return resp

    @staticmethod
    def _as_post(kind: str, item: dict) -> dict:
        return {"kind": kind, "id": item["id"], "link": item["link"], "modified": item["modified"], "raw": item["content"]["raw"]}

    def find(self, url: str, html: str | None = None) -> dict | None:
        """The published post or page at `url`. Tries the URL's last path segment as the slug first; sites
        with custom permalinks (the slug differs from the address) are found through the post id the live
        page carries (body class postid-N / page-id-N, or the ?p=N shortlink)."""
        slug = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
        if slug:
            for kind in ("posts", "pages"):
                resp = self._check(self.session.get(f"{self.base}/{kind}", params={"slug": slug, "context": "edit", "_fields": self.FIELDS}, timeout=40))
                for item in resp.json():
                    if norm_url(item["link"]) == norm_url(url) and item.get("status") == "publish":
                        return self._as_post(kind, item)
        if html is None:
            try:
                r = requests.get(url, headers={"User-Agent": BROWSER}, timeout=40)
                html = r.text if r.status_code == 200 else ""
            except requests.RequestException:
                html = ""
        ids = post_ids(html)
        for kind, post_id in ids:
            got = self.get(kind, post_id)
            if got and norm_url(got["link"]) == norm_url(url):
                return got
        return None

    def all_posts(self, per_page: int = 100, max_pages: int = 50):
        """Every published post and page with its raw content, `per_page` per request."""
        for kind in ("posts", "pages"):
            for page in range(1, max_pages + 1):
                resp = self.session.get(f"{self.base}/{kind}", timeout=120, params={
                    "per_page": per_page, "page": page, "status": "publish", "context": "edit", "_fields": self.FIELDS})
                if resp.status_code == 400 and page > 1:     # WordPress: page number past the last page
                    break
                items = self._check(resp).json()
                for item in items:
                    if item.get("status") == "publish":
                        yield self._as_post(kind, item)
                total = resp.headers.get("X-WP-TotalPages")
                if len(items) < per_page or (total and str(total).isdigit() and page >= int(total)):
                    break

    def get(self, kind: str, post_id: int) -> dict | None:
        resp = self.session.get(f"{self.base}/{kind}/{post_id}", params={"context": "edit", "_fields": self.FIELDS}, timeout=40)
        if resp.status_code == 404:
            return None
        item = self._check(resp).json()
        return self._as_post(kind, item) if item.get("status") == "publish" else None

    def save(self, kind: str, post_id: int, content: str, keep_modified: bool = False) -> str:
        """Save post content. keep_modified asks the AEO engine helper (infra/wordpress/aeo-engine-helper.php) to keep
        the post's modified date: it is honoured only when helper_features() has "keep_modified"."""
        resp = self._check(self.session.post(f"{self.base}/{kind}/{post_id}", params={"context": "edit", "_fields": "id,content"},
                                             json={"content": content}, timeout=60))
        return resp.json()["content"]["raw"]

    def helper_features(self) -> frozenset[str]:
        """Features of the AEO engine helper on this site ({"keep_modified", "seo_meta"}), empty when not installed.
        Contract: docs/engine-contracts.md (C5). Stub until the helper client lands."""
        return frozenset()

    def set_seo_meta(self, kind: str, post_id: int, title: str | None = None, description: str | None = None) -> bool:
        """Write the SEO plugin's title and/or meta description (Yoast or Rank Math) through the helper.
        Returns False when that is not possible on this site. Contract: docs/engine-contracts.md (C5)."""
        return False
