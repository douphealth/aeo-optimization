"""The WordPress corpus cache: a per-site index of every published post and page, kept between runs, so the fixer
does not download every post's content on every run (46-78 s per large site, measured 2026-12-08).

File: .cache/wp/<domain>.json.gz (relative to the repository or $AEO_HOME; gitignored; the workflow keeps it with
actions/cache). One entry per post: kind, id, link, modified, modified_gmt, title, a hash of the raw content, the
linkable prose paragraphs (the text an engine link may go into, aeo.modules.fixer.post_summary), its H2/H3 texts
(heads, for the merge step) and the internal links (absolute href, whether it sits in running text, its class and title). No raw content is kept: every edit is
made in a fresh copy read from WordPress just before the save.

A sync reads the cheap listing (id, link, modified of every published item, no content), drops what is gone
(deleted, unpublished), and reads the content of what is new or changed: posts modified after the last sync
(modified_after, one day of overlap), then by id whatever the listing shows changed that the first read did not
bring (a new link, a post published with an old date), plus posts a sibling engine or this engine saved since
(saves that keep the modified date do not show in the listing). A missing, unreadable or week-old cache (no sync
of any kind for MAX_AGE) or one of an older VERSION is rebuilt with a full read.

v24: rolling reconciliation. The weekly full read (every site at once, gearuptofit 1,401 posts in 193 s on 2026-12-16)
spent the fix step's whole time budget: 0 of 46 planned fixes saved. Each entry now carries `read`, the day its
content was last read from WordPress; every incremental sync also reads again by id the posts of today's slot (a
stable hash of the key spreads them over RECONCILE_DAYS slots, about a seventh a day) and every entry read
RECONCILE_DAYS or more ago (a skipped run never stretches the week). So a post whose content changed without its date moving is still caught
within RECONCILE_DAYS, as with the full read, at about a seventh of its cost each day instead of all of it on one.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import time
from datetime import date, datetime, timedelta, timezone

from . import store

VERSION = 2                        # 2: entries carry "heads" (H2/H3 texts); an older cache is read again in full
MAX_AGE = timedelta(days=7)        # no sync of any kind for this long: read everything again
RECONCILE_DAYS = 7                 # every post's content is read again from WordPress at least this often (rolling)
RESOLVED_DAYS = 7                  # a link target that answered 200 is not asked again for this long
REDIRECT_DAYS = 3                  # ...a 301/308 for this long: the fixer re-checks the final page every run anyway
DEAD_DAYS = 3                      # ...a 404/410 (confirmed past page caches, in a run that trusted its 404s) for this long, for the resolution
                                   # only: a 404 unlinks a link, so the fixer asks it again (fresh) before any job uses
                                   # it (v24: gearuptofit re-confirmed some 300 dead addresses, 600 requests, every day)
OTHER_DAYS = 0                     # ...any other answer (an error, a 5xx) only the same day (0: today's runs)


def cache_path(domain: str):
    return store.path(".cache", "wp", f"{domain.lower().removeprefix('www.')}.json.gz")


def content_hash(raw: str) -> str:
    return hashlib.sha1((raw or "").encode("utf-8")).hexdigest()[:16]


def entry_hash(post: dict) -> str:
    return content_hash(post.get("raw") or "")


def _key(kind: str, pid) -> str:
    return f"{kind}:{pid}"


def load(domain: str) -> dict | None:
    p = cache_path(domain)
    try:
        with gzip.open(p, "rt", encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError, EOFError):
        return None
    if not isinstance(doc, dict) or doc.get("version") != VERSION or doc.get("domain") != domain.lower().removeprefix("www.") \
            or not isinstance(doc.get("posts"), dict):
        return None
    return doc


def load_checked(domain: str) -> dict:
    """The remembered link answers (`checked`) of a cache file load() refuses (an older entry format): they do not
    depend on the entry format, so a format change re-reads the posts but not every link (it cost 378 requests on
    2026-12-09). {} when there are none."""
    try:
        with gzip.open(cache_path(domain), "rt", encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError, EOFError):
        return {}
    if not isinstance(doc, dict) or doc.get("domain") != domain.lower().removeprefix("www."):
        return {}
    checked = doc.get("checked")
    return {k: c for k, c in checked.items() if isinstance(c, dict)} if isinstance(checked, dict) else {}


def save(domain: str, doc: dict) -> None:
    p = cache_path(domain)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    tmp.replace(p)


def _parse(value: str) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def entry(post: dict, summarize, day: str = "") -> dict:
    """The cached form of one post read with its content: no raw, a hash of it, what summarize(raw, link) says, and
    `read`: the day its content was read (rolling reconciliation)."""
    return {"kind": post["kind"], "id": post["id"], "link": post["link"], "modified": post.get("modified") or "",
            "modified_gmt": post.get("modified_gmt") or "", "title": post.get("title") or "",
            "hash": content_hash(post.get("raw") or ""), **summarize(post.get("raw") or "", post["link"]),
            **({"read": day} if day else {})}


def bucket(key: str) -> int:
    """The weekday slot (0 .. RECONCILE_DAYS-1) of a post: a stable hash of its key, the same on every runner."""
    return int(hashlib.sha1(key.encode("utf-8")).hexdigest()[:8], 16) % RECONCILE_DAYS


def legacy_read(key: str, full_sync: str) -> str:
    """v24 review: the read day counted for an entry written before entries carried one: the latest day on or before
    the cache's last full read (`full_sync`) that falls on the entry's own slot. Never later than the real read (so
    never more than RECONCILE_DAYS unverified), and spread over the slots: counting full_sync itself for every entry
    made all those not visited since come due together on full_sync + RECONCILE_DAYS (deployed 6 days after the full
    read: 6/7 of the site in one run). "" when unknown (due at once)."""
    try:
        f = date.fromisoformat(str(full_sync or "")[:10])
    except ValueError:
        return ""
    return str(f - timedelta(days=(f.toordinal() - bucket(key)) % RECONCILE_DAYS))


def reconcile_due(cached: dict, keys, today, fallback: str, skip=frozenset()) -> set[str]:
    """The cached posts (of `keys`, not in `skip`) whose content this run reads again although their date did not move:
    those of today's slot (bucket(key) == today's ordinal mod RECONCILE_DAYS) not read today, and every one read
    RECONCILE_DAYS or more ago (a skipped run never stretches the week). A second run the same day reads none again.
    `fallback`: the cache's last full read, for an entry written before entries carried their read day (legacy_read);
    "" makes such an entry due at once."""
    slot, day, limit = today.toordinal() % RECONCILE_DAYS, str(today), str(today - timedelta(days=RECONCILE_DAYS))
    out = set()
    for k in keys:
        if k not in cached or k in skip:
            continue
        read = str(cached[k].get("read") or legacy_read(k, fallback))[:10]
        if read <= limit or (read < day and bucket(k) == slot):
            out.add(k)
    return out


class Cache:
    """One site's corpus for this run. `posts`: key -> entry (raw only on the entries read this run, in `raw`)."""

    def __init__(self, domain: str, doc: dict | None, now: datetime):
        self.domain, self.now = domain.lower().removeprefix("www."), now
        self.doc = doc or {}
        self.posts: dict[str, dict] = {}
        self.raw: dict[str, str] = {}
        self.stats: dict = {}
        self._finals_seen: set[str] = set()     # addresses whose final page answer was noted this run

    def full(self, wp, summarize) -> None:
        self.posts, self.raw = {}, {}
        for post in wp.all_posts():
            k = _key(post["kind"], post["id"])
            self.posts[k] = entry(post, summarize, str(self.now.date()))
            self.raw[k] = post.get("raw") or ""
        self.doc = {"version": VERSION, "domain": self.domain, "full_sync": self.now.isoformat(timespec="seconds"),
                    "checked": self._checked()}
        self.stats.update(mode="full", read=len(self.posts))

    def incremental(self, wp, summarize, also: set[str]) -> None:
        cached = self.doc["posts"]
        listing = {_key(i["kind"], i["id"]): i for i in wp.post_index()}

        def stamp(e: dict) -> str:
            return str(e.get("modified_gmt") or e.get("modified") or "")
        # a post is unchanged only when the listing and the cached copy name the same address and the same, known
        # modified date; anything unknown (no date on either side, no cached hash) is read again (v19, C28.J)
        changed = {k for k, i in listing.items() if k not in cached or cached[k].get("link") != i["link"]
                   or not stamp(i) or not cached[k].get("hash") or stamp(cached[k]) != stamp(i)}
        want = changed | {k for k in listing if k in also or k.split(":", 1)[1] in also
                          or (listing[k].get("link") and listing[k]["link"] in also)}
        # v24: rolling reconciliation instead of a weekly full read (module docstring)
        rolling = reconcile_due(cached, list(listing), self.now.date(), str(self.doc.get("full_sync") or "")[:10], want)
        want |= rolling
        got: dict[str, dict] = {}
        # v19 (C28.J): only the posts that changed (or were saved with their date kept, `also`) are read, by id, 100 a
        # request. The former modified_after listing (newest date seen minus a day) also re-read every unchanged post
        # dated inside that day: gearuptofit read 274 posts for 6 changed on 2026-12-10, 293 for 26 on 12-11.
        rest: dict[str, list] = {}
        for k in sorted(want - set(got)):
            kind, pid = k.split(":", 1)
            rest.setdefault(kind, []).append(int(pid))
        for kind, ids in rest.items():
            for post in wp.posts_by_ids(kind, ids):
                got[_key(post["kind"], post["id"])] = post
        self.posts = {}
        for k, i in listing.items():
            if k in got:
                self.posts[k] = entry(got[k], summarize, str(self.now.date()))
                self.raw[k] = got[k].get("raw") or ""
            elif k in cached:
                self.posts[k] = {**cached[k], "link": i["link"]}
            # listed but neither cached nor readable by id: left out until the next sync reads it
        self.stats.update(mode="incremental", listed=len(listing), read=len(got), gone=len(set(cached) - set(listing)),
                          changed=len(changed), wanted=len(want), reconciled=len(rolling),
                          drifted=sum(1 for k in rolling if k in got and entry_hash(got[k]) != cached[k].get("hash")))

    def update(self, post: dict, raw: str, summarize) -> None:
        """After a save: the entry follows the saved content, so the next run does not plan the same edit again."""
        k = _key(post["kind"], post["id"])
        self.posts[k] = entry({**post, "raw": raw}, summarize, str(self.now.date()))
        self.raw[k] = raw

    def _checked(self) -> dict:
        """exact key -> {"day", "status", "location"} of every address looked at lately (older caches kept only the
        days of 200s, as "resolved")."""
        doc = self.doc or {}
        if isinstance(doc.get("checked"), dict):
            return doc["checked"]
        return {k: {"day": d, "status": 200} for k, d in (doc.get("resolved") or {}).items() if isinstance(d, str)}

    def last_checked(self, exact: str) -> str:
        """The day this address was last resolved ("" when never): the oldest go first, so every address gets its turn."""
        return str((self._checked().get(exact) or {}).get("day") or "")

    def known(self, exact: str) -> dict | None:
        """The remembered answer while it still counts: a 200 for RESOLVED_DAYS, a 301/308 for REDIRECT_DAYS, a 404/410
        for DEAD_DAYS, any other answer for OTHER_DAYS."""
        c = self._checked().get(exact)
        if not isinstance(c, dict) or not c.get("day"):
            return None
        st = c.get("status")
        days = RESOLVED_DAYS if st == 200 else REDIRECT_DAYS if st in (301, 308) \
            else DEAD_DAYS if st in (404, 410) and not c.get("untrusted") else OTHER_DAYS
        if str(c["day"]) < str((self.now - timedelta(days=days)).date()):
            return None
        return {"status": c.get("status"), "location": c.get("location")}

    def final_kept(self, exact: str) -> str:
        """Why this redirecting address's final page cannot take its links, as the fixer found it while the 301/308
        is remembered ("" when not known): it only keeps links as they are, so it stands for a request until the
        address is resolved again (REDIRECT_DAYS), which forgets it."""
        c = self._checked().get(exact)
        if not isinstance(c, dict) or not c.get("final_no") or self.known(exact) is None:
            return ""
        return str(c["final_no"])

    def remember_final(self, exact: str, why: str) -> None:
        """Note this run's answer; it stands for a request (final_kept) only once two runs gave the same one, so one
        odd answer (a cached canonical, a page briefly elsewhere) never keeps a link for days."""
        checked = self._checked()
        c = checked.get(exact)
        if not isinstance(c, dict) or c.get("status") not in (301, 308) or exact in self._finals_seen:
            return
        self._finals_seen.add(exact)
        if c.get("final_seen") == why:
            checked[exact] = {**c, "final_no": why}
        else:
            checked[exact] = {**{k: v for k, v in c.items() if k != "final_no"}, "final_seen": why}
        self.doc["checked"] = checked

    def forget_final(self, exact: str) -> None:
        """This run found the final page can take the links: any earlier answer is dropped."""
        checked = self._checked()
        c = checked.get(exact)
        if isinstance(c, dict) and ("final_seen" in c or "final_no" in c):
            checked[exact] = {k: v for k, v in c.items() if k not in ("final_seen", "final_no")}
            self.doc["checked"] = checked

    def remember(self, exact: str, result: dict, trusted: bool = True) -> None:
        """Note this run's answer. A 404/410 from a run whose 404s were not trusted (the fixer's mass-404 check, or no
        such check) is `untrusted`: kept for the same day only, like any other answer (v24 review)."""
        checked = self._checked()
        dead = result.get("status") in (404, 410)
        checked[exact] = {"day": str(self.now.date()), "status": result.get("status"),
                          **({"location": result["location"]} if result.get("location") else {}),
                          **({"untrusted": True} if dead and not trusted else {})}
        self.doc["checked"] = checked
        self.doc.pop("resolved", None)

    def write(self) -> None:
        since = str((self.now - timedelta(days=RESOLVED_DAYS)).date())
        mods = [p.get("modified") for p in self.posts.values() if p.get("modified")]
        doc = {"version": VERSION, "domain": self.domain, "full_sync": self.doc.get("full_sync") or self.now.isoformat(timespec="seconds"),
               "synced": self.now.isoformat(timespec="seconds"), "max_modified": max(mods) if mods else "",
               "checked": {k: c for k, c in self._checked().items() if str(c.get("day") or "") >= since},
               "posts": self.posts}
        save(self.domain, doc)
        self.doc = doc


def sync(wp, domain: str, summarize, now: datetime | None = None, also=(), log=print) -> Cache:
    """This run's corpus of `domain`: incremental from the cache when it is there and less than MAX_AGE old (and the
    client offers the cheap listing), else a full read. `also`: post ids or links to read again whatever their dates
    say (saves made with the modified date kept), or a function of the last sync's day returning them. Writes the cache back; a failed write is logged, never fatal."""
    now = now or datetime.now(timezone.utc)
    began = time.monotonic()
    doc = load(domain)
    if doc is None and (checked := load_checked(domain)):
        doc = {"checked": checked}          # no posts: a full read below, keeping what the links answered lately
    c = Cache(domain, doc, now)
    # v24: the age that forces a full read is the last sync of any kind (rolling reconciliation keeps entries fresh);
    # a cache untouched for MAX_AGE has every entry due anyway, and one listing read is the cheaper way to read them
    full_at = _parse((doc or {}).get("full_sync") or "")
    last_at = _parse((doc or {}).get("synced") or "") or full_at
    if doc and full_at and last_at and now - last_at < MAX_AGE and callable(getattr(wp, "post_index", None)):
        since = str(doc.get("synced") or doc.get("full_sync") or "")[:10]
        c.incremental(wp, summarize, {str(a) for a in (also(since) if callable(also) else also)})
    else:
        c.full(wp, summarize)
    c.stats["seconds"] = round(time.monotonic() - began, 1)
    try:
        c.write()
    except OSError as exc:
        log(f"[{domain}] corpus cache not written ({type(exc).__name__})")
    return c
