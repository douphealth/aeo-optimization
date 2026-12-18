"""Minimal WordPress REST client: find a post by its public URL, read its raw content, save it.

Authentication is a WordPress Application Password in WP_AUTH_<DOMAIN>, the same secret names the
portfolio's other engines use, e.g. WP_AUTH_PLANTASTICHAVEN_COM="user:abcd efgh ijkl mnop qrst uvwx".
Never put it in sites.yaml or commit it.

Sites that run the AEO engine helper (infra/wordpress/aeo-engine-helper.php, installed by
infra/install_helper.py) answer GET /wp-json/aeo/v1/ping and offer two more things: a save that keeps the
post's modified date (for markup and link fixes, which are not content changes), and the Yoast or Rank Math
SEO title and description over REST.
"""
from __future__ import annotations

import os
import re
import secrets
import threading
from urllib.parse import urlsplit

import requests

from . import journal, sharedlocks
from .config import norm_url
from .http import BROWSER


class NoAccess(Exception):
    """The site refused to show or save raw post content."""


class WriteConflict(Exception):
    """v20 (C29.A): nothing was saved: the post changed since the copy being edited (someone else saved it), or the
    shared write lock was refused (LockRefused). The caller skips the write and tries again on a later run."""


class LockRefused(WriteConflict):
    """enforce mode of the shared write lock: another engine holds the page, the token was lost, or the lock store
    cannot be reached (fail closed). Nothing was saved."""


class LockDeferred(LockRefused):
    """enforce mode past the run's locked-write cap (sharedlocks.max_writes): not saved, tried again next run."""


class SafetyHold(WriteConflict):
    """The operation had insufficient evidence or exceeded its safety budget; no request was sent."""

    def __init__(self, code: str, reason: str):
        super().__init__(reason)
        self.code = code


class JournalPending(LockDeferred):
    """v22 (C32.B): an earlier run's write to this post has an outcome nobody settled (a lost answer) and the live
    post cannot settle it: nothing new is sent to the post until it is settled. Tried again next run."""


def usable_link(link: str) -> bool:
    """A post link that names the page itself: not a draft's home/?p=ID (norm_url drops the query, which would lock
    the home page) and not the bare home address."""
    try:
        parts = urlsplit(str(link or ""))
    except ValueError:
        return False
    return bool(parts.netloc) and not parts.query and bool(parts.path.strip("/"))


GATEWAY_STATUS = {502, 504, 520, 524}
_LOCAL_INIT = threading.Lock()     # v23 review: one per-thread state object per client, even when made lazily


NEVER_SENT = (requests.ConnectTimeout, requests.exceptions.InvalidURL, requests.exceptions.MissingSchema,
              requests.exceptions.InvalidSchema)


def _no_connection(exc: BaseException) -> bool:
    """A ConnectionError raised before there was a connection (urllib3: the name did not resolve, the host refused)."""
    return isinstance(exc, requests.ConnectionError) and bool(re.search(
        r"NameResolutionError|NewConnectionError|Failed to resolve|Failed to establish a new connection", repr(exc)))


def answered(resp):
    """The answer to a request that changes something, for use inside `send` (mutate, WordPress._write): an error status
    raises there, so the journal says "failed", or the gateway's 502/504 goes the ambiguous way (C31.D); never "done"."""
    if resp.status_code >= 400:
        raise requests.HTTPError(f"HTTP {resp.status_code}", response=resp)
    return resp


def status_of(exc: BaseException):
    """The HTTP status an error carries, or None."""
    return getattr(getattr(exc, "response", None), "status_code", None)


def ambiguous(exc: BaseException) -> bool:
    """A request error after which the change may have been made: the answer was lost (read timeout, dropped
    connection, a body cut off mid-transfer), a proxy or CDN in front answered while PHP may still be saving (502,
    504, Cloudflare 520/524), or the answer came back but could not be read (a body that is not JSON, a field missing:
    ValueError, KeyError, TypeError raised while reading it). A connect timeout, an address that does not resolve or
    refuses the connection and an invalid URL never reached the server; any other HTTP error status is WordPress's own
    answer (v21 review, C30.B)."""
    if isinstance(exc, NEVER_SENT) or _no_connection(exc):
        return False
    if isinstance(exc, requests.HTTPError):
        return getattr(getattr(exc, "response", None), "status_code", None) in GATEWAY_STATUS
    if isinstance(exc, (requests.Timeout, requests.ConnectionError, requests.exceptions.ChunkedEncodingError,
                        requests.exceptions.ContentDecodingError)):
        return True
    return isinstance(exc, (ValueError, KeyError, TypeError))


def mutate(wp, op: str, kind: str, post_id, scopes, send, url: str | None = None, **extra):
    """Run `send` (one WordPress or helper request that changes something) under the page's shared write lock and the
    write journal (WordPress._write). Every mutation outside this class (prune's robots field, consolidate's redirect
    map) goes through here; an object that is not a WordPress client (a test's stand-in) just sends."""
    write = getattr(wp, "_write", None)
    if write is None:
        return send()
    return write(op, kind, post_id, scopes, send, url=url, **extra)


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


# what the helper may offer; anything else in its answer is ignored
HELPER_FEATURES = frozenset({"keep_modified", "seo_meta",
                             "robots", "redirects"})   # robots: version 3 (prune); redirects: version 4 (consolidate)


def nocache() -> dict:
    """A one-off query parameter for the helper's ping. Page caches such as LiteSpeed Cache store a guest's
    "no route" answer for /wp-json/aeo/v1/ping and serve it at server level, before WordPress checks the login;
    seen on gearuptogrow.com on 2026-12-01 (x-litespeed-cache: hit). A new URL each time always reaches WordPress."""
    import secrets
    return {"aeo_nc": secrets.token_hex(6)}
# the post meta keys each SEO plugin reads its title and description from (registered for REST by the helper)
SEO_KEYS = {"yoast": ("_yoast_wpseo_title", "_yoast_wpseo_metadesc"),
            "rankmath": ("rank_math_title", "rank_math_description")}
# the SEO plugins' template variables (%%title%% in Yoast, %title% or %customfield(name)% in Rank Math)
TEMPLATE_VAR = {"yoast": re.compile(r"%%[\w-]+%%"), "rankmath": re.compile(r"%[\w-]+(?:\([^()%]*\))?%")}
OCTET = re.compile(r"%[0-9a-f]{2}", re.I)


def sanitizer_changes(value: str, seo_plugin: str, keeps_vars: bool = True) -> bool:
    """Would WordPress store something else than `value` in an SEO field? Its text sanitizers strip tags and turn a
    lone "<" into &lt;, and strip %XX octets: outside the plugin's template variables with helper version 2 or later
    (`keeps_vars`), everywhere with version 1 (core's sanitize_text_field). A value it changes would overwrite the
    field with text nobody approved, and could never be confirmed."""
    rx = TEMPLATE_VAR.get(seo_plugin) if keeps_vars else None
    return "<" in value or bool(OCTET.search(rx.sub("", value) if rx else value))


class WordPress:
    # content.raw / title.raw only (nested _fields, WordPress 5.3+; application passwords need 5.6): WordPress then skips
    # the_content, which renders every block, shortcode and plugin filter of the post for a field the engine never
    # reads (the rendered copy it checks is the live page). context=edit is what makes raw available.
    FIELDS = "id,link,modified,modified_gmt,title.raw,content.raw,status"
    INDEX_FIELDS = "id,link,modified,modified_gmt,status"
    read_workers = 1        # listing pages read at once by all_posts (the fixer sets the site's link_workers)

    def __init__(self, domain: str, session: requests.Session | None = None):
        self.root = f"https://{domain}/wp-json"
        self.base = f"{self.root}/wp/v2"
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": BROWSER})
        if session is None:
            self.session.auth = auth_for(domain)
        self._owner = threading.get_ident()
        self._local = threading.local()
        self._helper: dict | None = None
        self.last_modified: str | None = None    # the modified time WordPress reported for the last save
        self.domain = domain
        self._seen: dict = {}      # (kind, id) -> (sha1 of the raw content last read or saved, link): C29.A

    # ---- v20 (C29.A): the copy being edited, the shared write lock and the write journal at the write boundary ----

    def _seen_map(self) -> dict:
        if not isinstance(getattr(self, "_seen", None), dict):
            self._seen = {}
        return self._seen

    def _post(self, kind: str, item: dict) -> dict:
        """_as_post, remembering the copy read: a save of this post later checks that the post still holds it."""
        post = self._as_post(kind, item)
        try:
            self._seen_map()[(kind, int(post["id"]))] = (sharedlocks.revision(post["raw"]), post["link"])
        except (TypeError, ValueError, KeyError):
            pass
        return post

    def _domain(self) -> str:
        d = getattr(self, "domain", None)
        if d:
            return d
        return (urlsplit(getattr(self, "root", "") or "").hostname or "")

    def _url_for(self, kind: str, post_id, url: str | None = None, slug: str | None = None,
                 *, verified: bool = False) -> str:
        """The page address a mutation locks: given, else the one this client locked for the post earlier in the run,
        else the one read for this post, else (only when the lock takes part) WordPress's own link for the post id.
        A link with a query or no path (a draft's home/?p=ID) never names the page: then the post's permalink
        template with its slug (WordPress's own), else the slug under the site's home."""
        if not verified and url and usable_link(url):
            return url
        try:
            pid = int(post_id)
        except (TypeError, ValueError):
            pid = None
        own = self._wrote_map().get((kind, pid)) if pid is not None else None
        if own and not verified:
            return own
        seen = self._seen_map().get((kind, pid)) if pid is not None else None
        if seen and usable_link(seen[1]):
            return seen[1]
        # a verified target is WordPress's own link for the id whether or not a lock store takes part (v24: observe
        # with no store returned "" here, so every post the run had not read was held as an unproven target)
        if not pid or (not verified and not sharedlocks.active()):
            return "" if verified else url or ""
        try:
            resp = self.session.get(f"{self.base}/{kind}/{pid}", timeout=40, params={
                "context": "edit", "_fields": "id,status,slug,link,permalink_template,generated_slug"})
            item = resp.json() if resp.status_code == 200 else {}
        except Exception:
            item = {}
        item = item if isinstance(item, dict) else {}
        if verified and str(item.get("id")) != str(pid):
            return ""
        link = str(item.get("link") or "")
        if usable_link(link) and not slug:
            return link
        name = str(slug or item.get("slug") or item.get("generated_slug") or "").strip("/")
        tmpl = str(item.get("permalink_template") or "")
        if name and ("%postname%" in tmpl or "%pagename%" in tmpl):
            got = tmpl.replace("%postname%", name).replace("%pagename%", name)
            if usable_link(got):
                return got
        if usable_link(link):
            return link
        if name and not verified:
            return f"https://{self._domain()}/{name}/"
        return "" if verified else url or ""

    def _wrote_map(self) -> dict:
        """(kind, id) -> page address of every post this client sent a write for in this run: for the shared lock a
        later write to the same post is the engine's own follow-up (sharedlocks restore semantics, v20 review). It says
        nothing about the owner's limits or the journal: only `with sharedlocks.restoring()` is a rollback (C31.D)."""
        if not isinstance(getattr(self, "_wrote", None), dict):
            self._wrote = {}
        return self._wrote

    def _write(self, op: str, kind: str, post_id, scopes, send, url: str | None = None, expect=None, pre=None,
               reconcile=None, what=None, check: dict | None = None, **extra):
        """One mutation: take the page's shared lock (sharedlocks.guard; observe logs, enforce refuses with
        LockRefused), run `pre` (the copy check: may raise WriteConflict, or return a value that makes the request
        unnecessary), check the fencing token right before the request, journal "sent", send, journal "done" or
        "failed", release the lock.

        v21 (C30.B): the "sent" line must be stored or nothing is sent (journal.JournalError); every line carries `op_id`,
        stable across runs and retries for the same change and different for a different one (`what`: the values the
        request sets, hashed into the id only, never stored on the line). A request whose answer was lost after it may have reached
        WordPress (a read timeout, a dropped connection) is never retried blind: `reconcile()` re-reads the post and
        returns ("done", value) when it holds the change, else ("unknown", None): a copy still without the change is no
        proof the save will not land a moment later (v21 review), so the line stays unfinished (may have landed);
        without `reconcile` the line is "unknown" too.

        C31.D: only a rollback (sharedlocks.restoring, around every one the engine makes) passes the owner's limits and
        goes ahead without its "sent" line; a second new edit of a post (a merge's redirect after its keeper save, an SEO
        field after a content save) is a write like the first.

        v22 review (C32.B): a field write passes `check` ({"settle_by": status | meta | redirect, "expect": the hash
        of what it sets (journal.expect_hash), "expect_keys", ...}), stored on its "sent" line only, so a later run can
        settle a lost answer from the field itself (journal.settle_field), not only content saves from rev_after."""
        # A receipt is scoped to this thread and this attempted write, never a previous save. `sent` turns True only
        # right before the request goes out: a refusal before it (lock, journal gate, owner limits, copy check, the
        # "sent" line not stored) leaves it False, so a caller can tell "nothing was sent" from "outcome unknown".
        tls = self._tls()
        tls.write_receipt, tls.sent = None, False
        req, dom = secrets.token_hex(6), self._domain()
        if why := sharedlocks.authority_problem():
            journal.record(op, dom, "refused", req=req, kind=kind, post_id=post_id,
                           hold="authority", why=why)
            raise LockRefused(why)
        # A redirect mutates its *source* path, not its destination post. A post edit instead locks
        # WordPress's own URL for that post ID, not a possibly outdated path supplied by a caller.
        verified = bool(post_id and kind in ("posts", "pages") and not op.startswith("redirect_"))
        url = self._url_for(kind, post_id, url, verified=verified)
        try:
            page = urlsplit(url)
            owned = (usable_link(url) and page.scheme in ("https", "http") and not page.username
                     and (page.hostname or "").lower().removeprefix("www.") == dom.lower().removeprefix("www."))
        except ValueError:
            owned = False
        if not owned:
            why = "Cannot prove the target is an owned WordPress page; nothing sent"
            journal.record(op, dom, "refused", req=req, kind=kind, post_id=post_id,
                           hold="target_evidence", why=why)
            raise SafetyHold("target_evidence", why)
        try:
            own = (kind, int(post_id)) if post_id else None
        except (TypeError, ValueError):
            own = None
        undo = sharedlocks.restoring_now()
        sets = extra.get("rev_after") or sorted((k, str(v)) for k, v in extra.items())
        oid = journal.op_id(op, dom, kind, post_id, sets if what is None else [sets, what])
        base = {"req": req, "op_id": oid, "kind": kind, "post_id": post_id, "url": url,
                **({"restore": True} if undo else {})}
        if op == "save" and pre is None:
            why = "No authenticated before-copy check accompanies this save; nothing sent"
            journal.record(op, dom, "refused", **base, hold="copy_missing", why=why)
            raise SafetyHold("copy_missing", why)
        if not undo and post_id:
            self._journal_gate(op, dom, post_id, base)
        try:
            # A request-specific key prevents two AEO runners with the same plan/body inheriting
            # one fence token. The journal's separate op_id still identifies the same proposed change.
            with sharedlocks.guard(url, scopes, expect, key=f"aeo:{req}", restore=undo, required=True) as g:
                if pre is not None:
                    try:
                        skip = pre()
                    except WriteConflict as exc:
                        journal.record(op, dom, "conflict", **base,
                                       hold=getattr(exc, "code", "revision_conflict"), why=str(exc)[:200])
                        raise
                    if skip is not None:
                        journal.record(op, dom, "skipped", **base, why="the live post already holds this change")
                        return skip
                try:
                    from . import limits
                    # the shared cross-worker quota: always under enforce (fail closed); under observe whenever the store
                    # is configured and answered this guard (v24 review); with no store (or one that cannot be reached)
                    # observe counts the journal's local ceilings only
                    shared = g.lk.store if g.lk is not None and (g.m == "enforce" or g.store_reachable) else None
                    limits.reserve(op, dom, restoring=undo, assert_fence=g.check, shared_store=shared,
                                   **base, token=g.token or None,
                                   lock_mode=sharedlocks.mode(), lock_notes=list(getattr(g, "notes", None) or []) or None,
                                   **extra, **(check or {}))
                    tls.write_receipt = {"request_id": req, "op_id": oid, "op": op, "post_id": post_id}
                except journal.JournalError as exc:
                    # v21 review: a restore of the engine's own change (or an owner undo) goes ahead without its line:
                    # leaving the engine's change live is worse than an unjournaled undo. Never a new write.
                    if not undo:
                        raise
                    print(f"[journal] WARNING {exc}: the restore of {kind}/{post_id} goes ahead without its journal line",
                          flush=True)
                if own is not None and url:
                    self._wrote_map().setdefault(own, url)
                try:
                    tls.sent = True
                    out = send()
                except Exception as exc:
                    why = f"{type(exc).__name__}: {str(exc)[:160]}"
                    if not ambiguous(exc):
                        journal.record(op, dom, "failed", **base, why=why)
                        raise
                    state, value = "unknown", None
                    if reconcile is not None:
                        try:
                            state, value = reconcile()
                        except Exception as rexc:
                            why += f"; re-read failed: {type(rexc).__name__}"
                    journal.record(op, dom, state, **base, why=why, reconciled=reconcile is not None or None)
                    if state == "done":
                        return value
                    raise
                journal.record(op, dom, "done", **base)
                return out
        except SafetyHold as exc:
            # Evidence holds raised by pre() were already recorded there.
            if exc.code not in ("copy_missing", "copy_unreadable"):
                journal.record(op, dom, "deferred", **base, hold=exc.code, why=str(exc)[:200])
            raise
        except sharedlocks.Deferred as exc:
            journal.record(op, dom, "deferred", **base, hold="lock_run_budget", why=str(exc)[:200])
            raise LockDeferred(str(exc)) from None
        except sharedlocks.Refused as exc:
            journal.record(op, dom, "refused", **base, hold="shared_fence", why=str(exc)[:200])
            raise LockRefused(str(exc)) from None

    def _tls(self) -> threading.local:
        """This client's per-thread state (receipts, sessions), made once under a lock when a client was built without
        it: two threads must never each make one and lose the other's receipt (v23 review)."""
        tls = getattr(self, "_local", None)
        if tls is None:
            with _LOCAL_INIT:
                tls = getattr(self, "_local", None)
                if tls is None:
                    tls = self._local = threading.local()
        return tls

    @property
    def last_write_receipt(self) -> dict | None:
        """Exact identity of this thread's most recent journaled send, not proof it landed."""
        return getattr(getattr(self, "_local", None), "write_receipt", None)

    @property
    def last_write_sent(self) -> bool | None:
        """Whether this thread's most recent write reached its request (True: may have landed; False: refused or
        skipped before anything was sent); None before any write in this thread."""
        return getattr(getattr(self, "_local", None), "sent", None)

    def forget_last_write(self) -> None:
        """Clear this thread's receipt before a write whose outcome the caller will read (aeo/prepared.py)."""
        tls = self._tls()
        tls.write_receipt, tls.sent = None, None

    def _journal_gate(self, op: str, dom: str, post_id, base: dict) -> None:
        """v22 (C32.B): before any new write to a post, every earlier run's write to it whose outcome is open ("sent"
        with no outcome: a lost answer, "unknown") is settled from the live post (journal.settle_from: done, failed or
        superseded; never sent again). One that cannot be settled is noted "unresolved" for this run and the new write
        is deferred (JournalPending); after journal.DEAD_LETTER_RUNS runs it is one owner row (doctor). An unreadable
        journal is no evidence that nothing is open: deferred too. A rollback (restoring) never waits here."""
        try:
            rows = journal.entries(dom, None)
        except Exception as exc:  # noqa: BLE001 - fail closed
            why = f"the write journal could not be read ({type(exc).__name__}): nothing new is sent to {post_id}"
            journal.record(op, dom, "held", **base, why=why)
            raise JournalPending(why) from None
        open_ = journal.pending(dom, post_id, rows=rows, other_runs=False)
        if not open_:
            return
        try:
            by_owner = journal.owner_settled(dom)
        except Exception:  # noqa: BLE001 - an unreadable queue settles nothing by the owner
            by_owner = set()
        copies: dict = {}
        left = []
        for line in open_:
            # Even a successful immediate read can race a request still in flight. A same-run
            # unknown must be held until a later run can reconcile it, not bypassed as a follow-up.
            if line.get("run") == journal.run_id():
                journal.note_unresolved(line, "same-run send may still be in flight", rows)
                left.append(line)
                continue
            k = str(line.get("kind") or "posts")
            if str(line.get("req") or "") in by_owner:
                phase, why = "superseded", "settled by the owner (the dead-letter row was closed): nothing sent again"
            elif line.get("settle_by"):
                try:
                    now = self._field_now(line)
                except Exception:  # noqa: BLE001 - unreadable settles nothing
                    now = None
                phase, why = journal.settle_field(line, now)
            else:
                if k not in copies:
                    try:
                        now = self._raw_now(k, int(post_id))
                        copies[k] = now[0] if now else None
                    except Exception:  # noqa: BLE001 - unreadable settles nothing
                        copies[k] = None
                phase, why = journal.settle_from(line, copies[k], rows)
            if phase:
                journal.settle(line, phase, why)
            else:
                journal.note_unresolved(line, why, rows)
                left.append(line)
        if left:
            why = (f"{len(left)} earlier write(s) to post {post_id} have an unresolved outcome (op "
                   f"{left[0].get('op_id') or left[0].get('req')}): nothing new is sent until it is settled")
            journal.record(op, dom, "held", **base, why=why)
            raise JournalPending(why)

    def _field_now(self, line: dict) -> dict | None:
        """{name: value} now of the names an open field write's line lists (`expect_keys`), read the way the write
        reads its own answer; None when unreadable or a name is not exposed (never guessed empty)."""
        how, keys = line.get("settle_by"), list(line.get("expect_keys") or [])
        kind, pid = str(line.get("kind") or "posts"), int(line.get("post_id") or 0)
        if how == "status":
            st = self.post_state(kind, pid)
            return {"status": st.get("status")} if st else None
        if how == "meta":
            resp = self._http().get(f"{self.base}/{kind}/{pid}", params={"context": "edit", "_fields": "id,meta"}, timeout=40)
            if resp.status_code in (401, 403, 404):
                return None
            meta = (self._check(resp).json() or {}).get("meta")
            if not isinstance(meta, dict) or not keys or not all(k in meta for k in keys):
                return None
            return {k: meta[k] for k in keys}
        if how == "redirect":
            from .modules.consolidate import redirect_tool
            tool, _ = redirect_tool(self)
            held = tool.listing() if tool is not None else None
            if held is None or not line.get("path_key"):
                return None
            return {"path": line["path_key"], "post_id": held.get(str(line["path_key"]), 0)}
        return None

    def _raw_now(self, kind: str, post_id: int) -> tuple[str, str] | None:
        """(raw content, modified) of the post as WordPress holds it now, in any status; None when it is gone."""
        resp = self._http().get(f"{self.base}/{kind}/{post_id}", params={"context": "edit", "_fields": "id,content.raw,modified"},
                                timeout=40)
        if resp.status_code == 404:
            return None
        item = self._check(resp).json()
        content = item.get("content") if isinstance(item, dict) else None
        if not isinstance(content, dict) or not isinstance(content.get("raw"), str):
            return None
        return content["raw"], str(item.get("modified") or "")

    def _http(self):
        """The session for this thread: `session` in the thread that made the client, a session of its own (same
        headers, auth and cookies) in any other, since a requests.Session is not safe to share between threads (the
        parallel listing and prefetch reads). A session a test stands in, or one with get/post replaced, is used as is."""
        s = self.session
        if threading.get_ident() == self._owner or type(s) is not requests.Session or {"get", "post"} & set(vars(s)):
            return s
        own = getattr(self._tls(), "session", None)
        if own is None:
            own = requests.Session()
            own.headers.update(s.headers)
            own.auth = s.auth
            own.cookies.update(s.cookies)
            self._tls().session = own
        return own

    def _listing(self, kind: str, params: dict, timeout: int):
        """GET one page of a REST listing, asked once more after a timeout, a lost connection or a 429/5xx (one slow page
        no longer throws away a whole full read); any other answer is returned as it came."""
        url = f"{self.base}/{kind}"
        for attempt in (1, 2):
            try:
                resp = self._http().get(url, timeout=timeout, params=params)
            except requests.RequestException:
                if attempt == 2:
                    raise
                continue
            if attempt == 2 or not (resp.status_code == 429 or resp.status_code >= 500):
                return resp
        raise AssertionError("unreachable")

    def _check(self, resp: requests.Response) -> requests.Response:
        if resp.status_code in (401, 403):
            raise NoAccess(f"{resp.status_code} from {resp.url.split('?')[0]}")
        resp.raise_for_status()
        return resp

    @staticmethod
    def _as_post(kind: str, item: dict) -> dict:
        title = item.get("title")
        title = (title.get("raw") or title.get("rendered") or "") if isinstance(title, dict) else str(title or "")
        return {"kind": kind, "id": item["id"], "link": item["link"], "modified": item["modified"],
                "modified_gmt": item.get("modified_gmt") or "", "title": title, "raw": item["content"]["raw"]}

    def find(self, url: str, html: str | None = None) -> dict | None:
        """The published post or page at `url`. Tries the URL's last path segment as the slug first; sites
        with custom permalinks (the slug differs from the address) are found through the post id the live
        page carries (body class postid-N / page-id-N, or the ?p=N shortlink). When two published items share
        the address, the one the live page serves wins; if the page names neither, none is returned, so the
        engine never edits a copy visitors cannot see."""
        slug = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
        matches: list[dict] = []
        if slug:
            for kind in ("posts", "pages"):
                try:
                    resp = self._check(self.session.get(f"{self.base}/{kind}", params={"slug": slug, "context": "edit", "_fields": self.FIELDS}, timeout=40))
                except Exception:
                    if matches:        # the pages lookup only looks for a second copy: a post already found stands
                        break
                    raise
                for item in resp.json():
                    if norm_url(item["link"]) == norm_url(url) and item.get("status") == "publish":
                        matches.append(self._post(kind, item))
        if len(matches) == 1:
            return matches[0]
        if html is None:
            try:
                r = requests.get(url, headers={"User-Agent": BROWSER}, timeout=40)
                html = r.text if r.status_code == 200 else ""
            except requests.RequestException:
                html = ""
        ids = post_ids(html)
        if matches:
            served = {(k, i) for k, i in ids}
            return next((m for m in matches if (m["kind"], m["id"]) in served), None)
        for kind, post_id in ids:
            got = self.get(kind, post_id)
            if got and norm_url(got["link"]) == norm_url(url):
                return got
        return None

    def _pages(self, kind: str, params: dict, per_page: int = 100, max_pages: int = 50, timeout: int = 120):
        """Every item of one REST listing, `per_page` per request (published only)."""
        for page in range(1, max_pages + 1):
            resp = self._listing(kind, {**params, "per_page": per_page, "page": page, "status": "publish", "context": "edit"},
                                 timeout)
            if resp.status_code == 400 and page > 1:     # WordPress: page number past the last page
                break
            items = self._check(resp).json()
            yield from (i for i in items if i.get("status") == "publish")
            total = resp.headers.get("X-WP-TotalPages")
            if len(items) < per_page or (total and str(total).isdigit() and page >= int(total)):
                break

    def _page(self, kind: str, params: dict, per_page: int, page: int, timeout: int = 120) -> tuple[list, int | None]:
        """One page of a REST listing (every status it returns) and X-WP-TotalPages; ([], None) past the last page."""
        resp = self._listing(kind, {**params, "per_page": per_page, "page": page, "status": "publish", "context": "edit"},
                             timeout)
        if resp.status_code == 400 and page > 1:
            return [], None
        items = self._check(resp).json()
        total = resp.headers.get("X-WP-TotalPages")
        return items, (int(total) if total and str(total).isdigit() else None)

    def all_posts(self, per_page: int = 100, max_pages: int = 50):
        """Every published post and page with its raw content, `per_page` per request. With read_workers > 1 the first
        page of posts and of pages are read at once, then every further page X-WP-TotalPages names, read_workers at a
        time (a full read of 337 posts took 119 s one page after another on 2026-12-09); the order is the same. A site
        that takes 2 requests at a time or fewer (a slow server) is read one page after another. Each page is asked
        once more after a timeout or a 5xx before the read fails."""
        workers = self._parallel()
        if workers == 1:
            for kind in ("posts", "pages"):
                for item in self._pages(kind, {"_fields": self.FIELDS}, per_page, max_pages):
                    yield self._post(kind, item)
            return
        from .http import pmap
        params = {"_fields": self.FIELDS}
        kinds = ("posts", "pages")
        firsts = dict(zip(kinds, pmap(lambda k: self._page(k, params, per_page, 1), kinds, workers=min(2, workers))))
        rest = [(k, p) for k in kinds for p in range(2, min(firsts[k][1] or 1, max_pages) + 1)
                if len(firsts[k][0]) >= per_page]
        pages = dict(zip(rest, pmap(lambda kp: self._page(kp[0], params, per_page, kp[1])[0], rest, workers=workers)))
        for kind in kinds:
            items, total = firsts[kind]
            chunks = [items] + [pages[(kind, p)] for p in range(2, min(total or 1, max_pages) + 1) if (kind, p) in pages]
            for chunk in chunks:
                yield from (self._post(kind, i) for i in chunk if i.get("status") == "publish")
            if total is None and len(items) >= per_page:     # no page count: the rest one page after another
                for item in self._pages_from(kind, params, per_page, max_pages, 2):
                    yield self._post(kind, item)

    def _pages_from(self, kind: str, params: dict, per_page: int, max_pages: int, start: int, timeout: int = 120):
        for page in range(start, max_pages + 1):
            items, total = self._page(kind, params, per_page, page, timeout=timeout)
            yield from (i for i in items if i.get("status") == "publish")
            if len(items) < per_page or (total and page >= total):
                break

    def _parallel(self) -> int:
        """Requests at once for a read-only listing: read_workers, but a site that takes 2 at a time or fewer (a slow
        server) is read one page after another (as all_posts)."""
        workers = max(1, int(self.read_workers or 1))
        return workers if workers > 2 else 1

    def post_index(self, per_page: int = 100, max_pages: int = 100):
        """The cheap listing: {"kind", "id", "link", "modified", "modified_gmt"} of every published post and page, no
        content (a few KB a page of 100). The corpus cache compares it with what it holds to find new, changed,
        unpublished and deleted posts. v27 (C38.D): with _parallel() > 1 the pages X-WP-TotalPages names after the
        first are read that many at a time, in the same order (gearuptofit: 15 pages one after another)."""
        def row(kind, item):
            return {"kind": kind, "id": item["id"], "link": item["link"], "modified": item.get("modified") or "",
                    "modified_gmt": item.get("modified_gmt") or ""}
        params = {"_fields": self.INDEX_FIELDS}
        workers = self._parallel()
        for kind in ("posts", "pages"):
            if workers == 1:
                for item in self._pages(kind, params, per_page, max_pages, timeout=60):
                    yield row(kind, item)
                continue
            from .http import pmap
            items, total = self._page(kind, params, per_page, 1, timeout=60)
            yield from (row(kind, i) for i in items if i.get("status") == "publish")
            if len(items) < per_page:
                continue
            if total is None:            # no page count: the rest one page after another
                for item in self._pages_from(kind, params, per_page, max_pages, 2, timeout=60):
                    yield row(kind, item)
                continue
            pages = list(range(2, min(total, max_pages) + 1))
            for chunk in pmap(lambda n: self._page(kind, params, per_page, n, timeout=60)[0], pages, workers=workers):
                yield from (row(kind, i) for i in chunk if i.get("status") == "publish")

    def posts_modified_after(self, after: str, per_page: int = 100, max_pages: int = 50):
        """Published posts and pages whose modified date (the site's time, as WordPress compares it) is after `after`
        (ISO 8601), with raw content (WordPress 5.7+ modified_after)."""
        for kind in ("posts", "pages"):
            for item in self._pages(kind, {"_fields": self.FIELDS, "modified_after": after, "orderby": "modified"},
                                    per_page, max_pages):
                yield self._post(kind, item)

    def posts_by_ids(self, kind: str, ids, per_page: int = 100):
        """Published items of `kind` with these ids, with raw content, `per_page` ids per request."""
        ids = sorted({int(i) for i in ids})
        chunks = [ids[at:at + per_page] for at in range(0, len(ids), per_page)]

        def read(chunk):
            return list(self._pages(kind, {"_fields": self.FIELDS, "include": ",".join(map(str, chunk))}, per_page, 1))
        if self._parallel() > 1 and len(chunks) > 1:
            # v27 (C38.D): read-only, _parallel() requests at once, same order (gearuptofit read 692 posts one request
            # of 100 after another: the fix step's 112 s corpus sync on 2026-12-18)
            from .http import pmap
            for items in pmap(read, chunks, workers=self._parallel()):
                yield from (self._post(kind, item) for item in items)
            return
        for chunk in chunks:
            for item in read(chunk):
                yield self._post(kind, item)

    def get(self, kind: str, post_id: int) -> dict | None:
        resp = self._http().get(f"{self.base}/{kind}/{post_id}", params={"context": "edit", "_fields": self.FIELDS}, timeout=40)
        if resp.status_code == 404:
            return None
        item = self._check(resp).json()
        return self._post(kind, item) if item.get("status") == "publish" else None

    def rendered(self, kind: str, post_id: int) -> str:
        """The post's rendered content (the_content with every block, shortcode and filter), read logged in: what the
        page shows in its body, never a CDN copy. Read-only. Tries the other kind when the id is not found."""
        for k in dict.fromkeys([kind, "pages" if kind == "posts" else "posts"]):
            resp = self._http().get(f"{self.base}/{k}/{post_id}", params={"_fields": "id,content.rendered,status"}, timeout=40)
            if resp.status_code == 404:
                continue
            item = self._check(resp).json()
            if not isinstance(item, dict) or item.get("status") != "publish":
                return ""          # a draft, trashed or private post is not what the public page shows
            content = item.get("content")
            return str((content or {}).get("rendered") or "") if isinstance(content, dict) else ""
        return ""

    def categories(self, kind: str, post_id: int) -> list[str]:
        """The names of a post's categories (read-only; [] for a page, which has none). Raises when they cannot be
        read: the caller decides what an unknown topic means."""
        if kind != "posts":
            return []
        resp = self._check(self.session.get(f"{self.base}/posts/{post_id}", params={"context": "edit", "_fields": "categories"},
                                            timeout=40))
        ids = [i for i in resp.json().get("categories") or [] if isinstance(i, int)]
        if not ids:
            return []
        resp = self._check(self.session.get(f"{self.base}/categories", params={"include": ",".join(map(str, ids[:50])),
                                                                               "per_page": 50, "_fields": "name"}, timeout=40))
        return [str(c.get("name") or "") for c in resp.json() or [] if isinstance(c, dict)]

    def post_state(self, kind: str, post_id: int) -> dict | None:
        """{"kind", "id", "status", "slug", "link", "modified"} of one post or page in any status, None when absent."""
        resp = self.session.get(f"{self.base}/{kind}/{post_id}", params={"context": "edit", "_fields": "id,status,slug,link,modified"},
                                timeout=40)
        if resp.status_code == 404:
            return None
        item = self._check(resp).json()
        return {"kind": kind, **{k: item.get(k) for k in ("id", "status", "slug", "link", "modified")}}

    STATES = "publish,future,draft,pending,private,trash"

    def state_by_url(self, url: str) -> dict | None:
        """Read only (v17): {"kind", "id", "status", "slug", "link", "modified"} of the post or page whose slug is the
        URL's last segment, in any status (a trashed post's slug carries "__trashed"); None when none matches."""
        slug = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
        if not slug:
            return None
        for kind in ("posts", "pages"):
            for s in (slug, f"{slug}__trashed"):
                resp = self._http().get(f"{self.base}/{kind}", params={"slug": s, "status": self.STATES, "context": "edit",
                                                                       "_fields": "id,status,slug,link,modified"}, timeout=40)
                if resp.status_code in (400, 404):
                    continue
                items = self._check(resp).json()
                for it in items if isinstance(items, list) else []:
                    if isinstance(it, dict):
                        return {"kind": kind, **{k: it.get(k) for k in ("id", "status", "slug", "link", "modified")}}
        return None

    def set_status(self, kind: str, post_id: int, status: str, slug: str | None = None, url: str | None = None) -> str:
        """Set a post's status ("draft" to take an unserved duplicate off the site, or the backed-up status and slug to
        restore it); never "trash" and never a delete. Returns the status WordPress reports after the save. Under the
        page's shared write lock (scopes content, links, status) and the write journal (C29.A)."""
        if status not in ("draft", "publish"):
            raise ValueError(f"status {status!r} is not one the engine sets")
        body = {"status": status, **({"slug": slug} if slug else {})}

        def send():
            return self._check(self.session.post(f"{self.base}/{kind}/{post_id}", params={"context": "edit", "_fields": "id,status"},
                                                 json=body, timeout=60))
        url = self._url_for(kind, post_id, url, slug=slug)
        check = {"settle_by": "status", "expect": journal.expect_hash({"status": status}), "expect_keys": ["status"]}
        resp = self._write("status", kind, post_id, sharedlocks.STATUS, send, url=url, check=check, status=status)
        return str(resp.json().get("status") or "")

    def helper(self) -> dict:
        """The helper's ping answer as {"version", "features", "seo_plugin"}, or {} when the helper is not installed
        or this login may not see it (401, 403, 404), or the site did not answer. Asked once per instance: a run
        decides once whether its saves can keep modified dates."""
        if self._helper is None:
            self._helper = {}
            try:
                resp = self.session.get(f"{self.root}/aeo/v1/ping", params=nocache(), timeout=30)
                data = resp.json() if resp.status_code == 200 else None
            except (requests.RequestException, ValueError):
                data = None
            if isinstance(data, dict) and isinstance(data.get("version"), int) and isinstance(data.get("features"), list):
                plugin = data.get("seo_plugin")
                self._helper = {"version": data["version"],
                                "features": frozenset(f for f in data["features"] if f in HELPER_FEATURES),
                                "extras": frozenset(str(e) for e in (data.get("extras") or []) if isinstance(e, str)),
                                "seo_plugin": plugin if plugin in SEO_KEYS else "none"}
        return self._helper

    def helper_features(self) -> frozenset:
        """{"keep_modified", "seo_meta"} or part of it; empty without the helper."""
        return self.helper().get("features", frozenset())

    def helper_extras(self) -> frozenset:
        """Optional helper capabilities the helper reports beside the v4 features (read only; v17 calls none)."""
        return self.helper().get("extras", frozenset())

    def seo_plugin(self) -> str:
        """"yoast", "rankmath" or "none", as the helper reports it ("none" without the helper)."""
        return self.helper().get("seo_plugin", "none")

    def save(self, kind: str, post_id: int, content: str, keep_modified: bool = False, expect: str | None = None,
             url: str | None = None) -> str:
        """Save the post's content. keep_modified asks the helper to leave the modified date as it was (a markup or
        link fix is not a content change, and Google asks for dates to move only with one); it is sent only when the
        helper offers it, so without the helper the date moves as usual. `last_modified` then holds the date
        WordPress reports, which lets the caller check that the date really stayed.

        v20 (C29.A), at the write boundary, under the page's shared write lock: the post is read again right before
        the save. When it already holds `content` nothing is sent (a re-run after a lost record never writes twice);
        when it no longer holds the copy being edited (`expect`, else the copy this client last read or saved of the
        post) WriteConflict is raised and nothing is saved: someone else changed the post since."""
        body: dict = {"content": content}
        if keep_modified and "keep_modified" in self.helper_features():
            body["aeo_keep_modified"] = True
        try:
            known = sharedlocks.revision(expect) if expect is not None else (self._seen_map().get((kind, int(post_id))) or (None,))[0]
        except (TypeError, ValueError):
            known = None

        def pre():
            if known is None:
                raise SafetyHold("copy_missing", "No authenticated before-copy for this content change; nothing sent")
            now = self._raw_now(kind, post_id)
            if now is None:
                raise SafetyHold("copy_unreadable", "Cannot re-read the WordPress revision; nothing sent")
            raw, modified = now
            if raw == content:
                self.last_modified = modified or None
                return raw
            if sharedlocks.revision(raw) != known:
                raise WriteConflict(f"{kind}/{post_id} changed since the copy being edited (modified {modified or '?'}): "
                                    "nothing saved")
            return None

        def send():
            resp = self._check(self.session.post(f"{self.base}/{kind}/{post_id}", params={"context": "edit", "_fields": "id,content.raw,modified"},
                                                 json=body, timeout=60))
            item = resp.json()
            self.last_modified = item.get("modified")
            return item["content"]["raw"]
        def reconcile():
            now = self._raw_now(kind, post_id)
            if now is None:
                return "unknown", None
            raw, modified = now
            if raw == content:
                self.last_modified = modified or None
                return "done", raw
            return "unknown", None        # the copy before it may still turn into the change: never "failed" here
        saved = self._write("save", kind, post_id, sharedlocks.CONTENT, send, url=url, expect=expect, pre=pre,
                            reconcile=reconcile, rev_before=known, rev_after=sharedlocks.revision(content))
        try:
            seen = self._seen_map().get((kind, int(post_id)))
            self._seen_map()[(kind, int(post_id))] = (sharedlocks.revision(saved), seen[1] if seen else (url or ""))
        except (TypeError, ValueError):
            pass
        return saved

    def get_seo_meta(self, kind: str, post_id: int) -> dict | None:
        """The SEO plugin's title and description as they are now ({"title", "description"}, "" when unset), read
        through the helper; None when they cannot be read (no helper, no supported SEO plugin, no access)."""
        keys = SEO_KEYS.get(self.seo_plugin())
        if "seo_meta" not in self.helper_features() or not keys:
            return None
        resp = self.session.get(f"{self.base}/{kind}/{post_id}", params={"context": "edit", "_fields": "id,meta"}, timeout=40)
        if resp.status_code in (401, 403, 404):
            return None
        meta = (self._check(resp).json() or {}).get("meta")
        if not isinstance(meta, dict) or not all(k in meta for k in keys):
            return None   # the fields are not exposed: never guess that they are empty
        return {"title": str(meta.get(keys[0]) or ""), "description": str(meta.get(keys[1]) or "")}

    def set_seo_meta(self, kind: str, post_id: int, title: str | None = None, description: str | None = None,
                     keep_modified: bool = True, url: str | None = None) -> bool:
        """Write the SEO title and/or meta description into the fields of the site's SEO plugin (Yoast or Rank Math)
        through the helper. True only when WordPress answers with the values written (after its own whitespace
        clean-up). False when it is not possible here (no helper, no supported SEO plugin, nothing to write, or the
        login may not), when WordPress's sanitizer would store other text (a "<" or a %XX octet: nothing is sent, so
        the field keeps its value and the owner pastes the text by hand), or when the answer does not show the values.
        A title or description alone is not a content change, so the modified date is kept when the helper can."""
        plugin = self.seo_plugin()
        keys = SEO_KEYS.get(plugin)
        if "seo_meta" not in self.helper_features() or not keys or (title is None and description is None):
            return False
        meta = {k: v for k, v in zip(keys, (title, description)) if v is not None}
        keeps_vars = self.helper().get("version", 0) >= 2
        if any(sanitizer_changes(v, plugin, keeps_vars) for v in meta.values()):
            return False
        body: dict = {"meta": meta}
        if keep_modified and "keep_modified" in self.helper_features():
            body["aeo_keep_modified"] = True
        same = lambda got: all(" ".join(str(got.get(k, "")).split()) == " ".join(v.split()) for k, v in meta.items())   # noqa: E731

        def send():
            item = answered(self.session.post(f"{self.base}/{kind}/{post_id}", json=body, timeout=60,
                                              params={"context": "edit", "_fields": "id,meta,modified"})).json()
            self.last_modified = item.get("modified")
            return item.get("meta") or {}

        def reconcile():
            now = answered(self._http().get(f"{self.base}/{kind}/{post_id}", timeout=40,
                                            params={"context": "edit", "_fields": "id,meta,modified"})).json()
            if not same(now.get("meta") or {}):
                return "unknown", None
            self.last_modified = now.get("modified")
            return "done", now["meta"]
        try:
            check = {"settle_by": "meta", "expect": journal.expect_hash(meta), "expect_keys": sorted(meta)}
            return same(self._write("seo_meta", kind, post_id, sharedlocks.META, send, url=url, reconcile=reconcile,
                                    fields=",".join(sorted(meta)), what=meta, check=check))
        except requests.HTTPError as exc:
            if status_of(exc) in (400, 401, 403, 404):
                return False
            raise

