"""Bounded same-run HTTP evidence for excluding healthy links from repair triage only."""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from hashlib import sha256
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

from .http import Fetched, is_challenge


@dataclass(frozen=True)
class PositiveLink:
    expires: float
    fingerprint: str
    revision: str


class LinkEvidence:
    """Never supplies redirect, dead-link, mutation, or verification evidence.

    A short-lived positive may postpone discovery of a newly broken link. It cannot authorize a change.
    Entries are not persisted or copied into the fixer's multi-day cache.
    """
    def __init__(self, maximum: int = 1024, seconds: float = 300, clock=monotonic):
        self.maximum, self.seconds, self.clock = maximum, seconds, clock
        self._data: OrderedDict[tuple[str, str, str], PositiveLink] = OrderedDict()
        self._lock = Lock()

    @staticmethod
    def _key(domain: str, url: str, vantage: str) -> tuple[str, str, str] | None:
        try:
            p = urlsplit(url)
            host = (p.hostname or "").lower().removeprefix("www.")
            if (vantage != "Googlebot" or p.scheme != "https" or not host or p.port is not None
                    or p.username or p.password or p.query or p.fragment
                    or host != domain.lower().removeprefix("www.")):
                return None
        except ValueError:
            return None
        return domain, url, vantage

    def remember(self, domain: str, url: str, vantage: str, value: Fetched) -> None:
        key = self._key(domain, url, vantage)
        if key is None:
            return
        headers = value.headers
        excluded_vary = set(headers.get("vary", "").lower().replace(" ", "").split(",")) - {
            "", "accept", "accept-language", "accept-encoding", "user-agent"
        }
        cache_control = headers.get("cache-control", "").lower()
        try:
            age = int(headers.get("age", "0"))
            if age < 0:
                raise ValueError("negative cached age")
            local_ttl = min([self.seconds] + [int(v.partition("=")[2].strip('"'))
                            for v in cache_control.replace(" ", "").split(",")
                            if v.startswith(("max-age=", "s-maxage="))]) - age
        except (ValueError, TypeError):
            local_ttl = 0
        usable = (getattr(value, "public_request", False) and local_ttl > 0
                  and value.status == 200 and not value.error and value.is_html
                  and value.url == url and value.final_url == url and not value.redirects and bool(value.text)
                  and "set-cookie" not in headers and not excluded_vary
                  and not any(k in cache_control for k in ("private", "no-store", "no-cache"))
                  and not is_challenge(value.status, headers, value.text))
        with self._lock:
            self._data.pop(key, None)
            if usable:
                fingerprint = sha256(value.text.encode("utf-8")).hexdigest()
                revision = headers.get("etag") or headers.get("last-modified") or fingerprint
                self._data[key] = PositiveLink(self.clock() + local_ttl, fingerprint, revision)
                while len(self._data) > self.maximum:
                    self._data.popitem(last=False)

    def positive(self, domain: str, url: str, vantage: str, *, operation: str,
                 public_request: bool, revision: str | None = None,
                 fingerprint: str | None = None) -> bool:
        if operation != "repair_triage" or not public_request:
            return False
        key = self._key(domain, url, vantage)
        with self._lock:
            row = self._data.get(key)
            if not row:
                return False
            if not 0 < row.expires - self.clock() <= self.seconds:
                self._data.pop(key, None)
                return False
            if (revision is not None and revision != row.revision
                    or fingerprint is not None and fingerprint != row.fingerprint):
                self._data.pop(key, None)
                return False
            return True
