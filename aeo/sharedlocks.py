"""The portfolio's shared URL write lock (engine v20, docs/engine-contracts.md C29.A): the protocol of
douphealth/amazon-optimization ace/locks.py, which the owner chose (2026-12-11) as the one lock authority of every engine
that saves WordPress posts. douphealth/index-engine speaks it too (engine/sharedlocks.py @ 15c6b85); this module is
the same protocol, byte for byte: record names, record shape, scopes, fencing tokens, expiry and compare-and-swap.

One JSON record per page, compare-and-swap on the record's version:

    locks/<host>/<sha1(norm_url)[:20]>.json
    {"url": "...", "fence": 41,
     "holders": [{"engine": "aeo", "scopes": ["content", "links"], "token": 41, "key": "<idempotency key>",
                  "revision": "<sha1 of the post body read>", "acquired": "...Z", "expires": "...Z"}]}

acquire() refuses while an unexpired holder of another engine shares a scope; otherwise it adds a holder whose token
is fence + 1, conditional on the version it read (of two engines racing, exactly one write lands). check() right
before the request proves the token is still live; release() drops it. A crashed holder expires after 30 minutes.

Scopes this engine takes (a shared scope is a clash; holders of other scopes stay, as in ACE):
    post body save (wp.save)                       content, links   (what ACE and Index Engine take for a body change)
    SEO title / description (wp.set_seo_meta)      meta
    robots noindex field (prune)                   indexing
    helper redirect map (consolidate)              redirect
    status change (duplicate_draft, merge draft)   content, links, status

Configuration (nothing is locked until the owner sets a store; tests never set one):
    AEO_LOCKS_URL (or ACE_LOCKS_URL)      github://<owner>/<repo>@<branch> | file:///<dir>
    AEO_LOCKS_TOKEN (or ACE_LOCKS_TOKEN)  a token that may write that branch (never the workflow's GITHUB_TOKEN)
    AEO_SHARED_LOCKS  observe (default) | enforce | off
        observe: take and release the lock, log what enforce would have refused, never block a save.
        enforce: no lock, no save (another engine holds the page, or the store cannot be reached: fail closed).
Read-only work never takes a lock and never stops for one.

Restores (v20 review): the engine's rollback of its own write of this run (wp.WordPress tracks the posts it sent a
write for) and every owner undo command (cli.UNDO_COMMANDS, `undo` below) are never stopped by a store that cannot be
reached or is not configured: they go ahead with observe semantics (logged, journaled), because refusing them would
leave the engine's own failed change on the live site. A page another engine holds is still refused, recorded
("restore_blocked") and reported by the caller: a restore never overwrites another engine's work silently.

Cost: against a github:// store one locked write is 5 API calls (read + write to acquire, read to check, read + write
to release) and 2 commits on the lock branch. GitHub's secondary limits on content-creating requests (about 80 a
minute, 500 an hour) could be hit by a large fixer run, so a run takes at most AEO_LOCKS_MAX_WRITES locked writes
(default 120 against a github:// store, unlimited for file://): past it, enforce defers the write to the next run
(sharedlocks.Deferred, never a refusal) and observe saves without taking the lock (logged). Restores are never capped.
"""
from __future__ import annotations

import base64
import contextvars
import functools
import hashlib
import json
import os
import random
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

ENGINE = "aeo"
CONTENT = ("content", "links")
META = ("meta",)
ROBOTS = ("indexing",)
REDIRECT = ("redirect",)
STATUS = ("content", "links", "status")
TTL_MINUTES = 30
CAS_TRIES = 5                  # v27: the minimum attempts; CAS_BUDGET_SECONDS bounds the rest (cas_attempts)
CAS_BUDGET_SECONDS = 3.0
CAS_MAX_TRIES = 60
MODES = ("off", "observe", "enforce")
GITHUB_MAX_WRITES = 120        # locked writes per run against a github:// store (5 API calls, 2 commits each)
EVENTS: list[dict] = []          # this process's lock events (observe refusals, enforce refusals), newest last
_events_lock = threading.Lock()


def log(msg: str) -> None:
    print(msg, flush=True)


def _note(kind: str, url: str, why: str) -> None:
    with _events_lock:
        EVENTS.append({"kind": kind, "url": url, "why": why[:200]})
        del EVENTS[:-500]


def _now():
    return datetime.now(timezone.utc)


def _iso(t):
    return t.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse(s):
    return datetime.fromisoformat(str(s).replace("Z", "+00:00"))


def cas_attempts(sleep=None, clock=None, rand=None, budget=None, base=0.02, cap=0.5):
    """Attempt numbers for a compare-and-swap loop (v27, C38.A). At least CAS_TRIES attempts, then more while
    CAS_BUDGET_SECONDS have not passed (at most CAS_MAX_TRIES), with jittered exponential back-off between them and
    no sleep after the last. A FileCAS write returns False while another process holds the record's .guard file, so
    five quick tries (~0.3 s) lost to a descheduled winner and held a slot as "budget unknown"; time-bounded
    retries let contention resolve to the true answer. The caller still fails closed when every attempt is lost."""
    sleep = sleep or time.sleep
    clock = clock or time.monotonic
    rand = rand or random.random
    end = clock() + (CAS_BUDGET_SECONDS if budget is None else budget)
    attempt = 0
    while True:
        yield attempt
        attempt += 1
        if attempt >= CAS_MAX_TRIES or (attempt >= CAS_TRIES and clock() >= end):
            return
        step = min(cap, base * 2 ** attempt)
        sleep(step * (0.5 + rand() / 2))


def norm_url(url: str) -> str:
    """ACE's join key (ace/config.py norm_url): host without www, path without trailing slash, no query or fragment."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        rest = url.strip().split("#", 1)[0].split("?", 1)[0]
        rest = rest.split("://", 1)[1] if "://" in rest else rest.removeprefix("//")
        host, _, path = rest.partition("/")
        return f"{host.lower().removeprefix('www.')}{('/' + path).rstrip('/') if path else ''}"
    return f"{parts.netloc.lower().removeprefix('www.')}{parts.path.rstrip('/')}"


def key_for(url: str) -> str:
    n = norm_url(url)
    return f"{n.split('/', 1)[0]}/{hashlib.sha1(n.encode()).hexdigest()[:20]}.json"


def revision(body) -> str:
    return hashlib.sha1(str(body).encode("utf-8")).hexdigest()


# ---------------------------------------------------------------- stores: read(key) -> (record|None, version); write

class FileCAS:
    GUARD_TTL = 60

    def __init__(self, root):
        self.root = Path(root)

    def read(self, key):
        path = self.root / key
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return None, None
        return json.loads(raw), hashlib.sha1(raw).hexdigest()

    def write(self, key, record, version):
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        guard_file = path.with_name(path.name + ".guard")
        try:
            fd = os.open(guard_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                if time.time() - guard_file.stat().st_mtime > self.GUARD_TTL:
                    guard_file.unlink(missing_ok=True)
                    fd = os.open(guard_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                else:
                    return False
            except OSError:
                return False
        try:
            current = hashlib.sha1(path.read_bytes()).hexdigest() if path.exists() else None
            if current != version:
                return False
            tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
            tmp.write_text(json.dumps(record, sort_keys=True), encoding="utf-8")
            tmp.replace(path)
            return True
        finally:
            os.close(fd)
            guard_file.unlink(missing_ok=True)


class GitHubCAS:
    API = "https://api.github.com"

    def __init__(self, repo, branch, token, session=None):
        import requests
        self.repo, self.branch = repo, branch
        self.session = session or requests.Session()
        if token:
            self.session.headers["Authorization"] = f"Bearer {token}"
        self.session.headers["Accept"] = "application/vnd.github+json"
        self.session.headers["User-Agent"] = "aeo-engine-locks"

    def _url(self, key):
        return f"{self.API}/repos/{self.repo}/contents/locks/{key}"

    def read(self, key):
        r = self.session.get(self._url(key), params={"ref": self.branch}, timeout=20)
        if r.status_code == 404:
            return None, None
        r.raise_for_status()
        body = r.json()
        return json.loads(base64.b64decode(body["content"])), body["sha"]

    def _missing_branch(self, r) -> bool:
        try:
            msg = str(r.json().get("message", ""))
        except ValueError:
            return False
        return "branch" in msg.lower() and ("not found" in msg.lower() or "does not exist" in msg.lower())

    def _create_branch(self) -> bool:
        """Create the lock branch from the default branch's head (the first lock in a new store), as ACE does."""
        repo = self.session.get(f"{self.API}/repos/{self.repo}", timeout=20)
        repo.raise_for_status()
        default = repo.json()["default_branch"]
        head = self.session.get(f"{self.API}/repos/{self.repo}/git/ref/heads/{default}", timeout=20)
        head.raise_for_status()
        r = self.session.post(f"{self.API}/repos/{self.repo}/git/refs", timeout=20,
                              json={"ref": f"refs/heads/{self.branch}", "sha": head.json()["object"]["sha"]})
        return r.status_code in (201, 422)  # 422: another run created it meanwhile

    def write(self, key, record, version):
        payload = {"message": f"lock {record.get('url', key)} fence {record.get('fence')}", "branch": self.branch,
                   "content": base64.b64encode(json.dumps(record, sort_keys=True).encode()).decode()}
        if version:
            payload["sha"] = version
        r = self.session.put(self._url(key), json=payload, timeout=20)
        if r.status_code in (404, 422) and not version and self._missing_branch(r) and self._create_branch():
            r = self.session.put(self._url(key), json=payload, timeout=20)  # first lock ever: the branch now exists
        if r.status_code == 409 or (r.status_code == 422 and self._sha_mismatch(r)):
            return False          # a lost race: the caller reads again and retries
        if r.status_code == 422:  # v27 review: refused for another reason (branch protection, a bad path): no retry
            raise RuntimeError(f"lock store refused the write (422): {self._message(r)[:120]}")
        r.raise_for_status()
        return True

    @staticmethod
    def _message(r) -> str:
        try:
            return str((r.json() or {}).get("message", ""))
        except (ValueError, AttributeError):
            return ""

    def _sha_mismatch(self, r) -> bool:
        """GitHub's 422 for a stale or missing sha: another writer changed the record (a lost compare-and-swap)."""
        return "sha" in self._message(r).lower()


def settings() -> tuple[str, str]:
    """(store url, token) from the environment; ('', '') when not configured. Never the workflow's GITHUB_TOKEN."""
    url = os.environ.get("AEO_LOCKS_URL") or os.environ.get("ACE_LOCKS_URL") or ""
    token = os.environ.get("AEO_LOCKS_TOKEN") or os.environ.get("ACE_LOCKS_TOKEN") or ""
    return url.strip(), token.strip()


def store_from(url, token=""):
    if not url:
        return None
    if url.startswith("file://"):
        raw = url[7:]
        if len(raw) >= 3 and raw[0].isalpha() and raw[1] == ":" and raw[2] in ("/", "\\"):
            return FileCAS(Path(raw))
        from urllib.request import url2pathname
        return FileCAS(Path(url2pathname(urlsplit(url).path)))
    if url.startswith("github://"):
        repo, _, branch = url[9:].partition("@")
        return GitHubCAS(repo, branch or "locks", token)
    raise ValueError("the shared lock store must start with github:// or file://")


def mode() -> str:
    m = (os.environ.get("AEO_SHARED_LOCKS") or "observe").strip().lower()
    return m if m in MODES else "observe"


# ACE and Index Engine use this Contents API branch as the cross-runner authority.
ACE_AUTHORITY = "github://douphealth/amazon-optimization@ace-locks"


def authority_problem() -> str:
    """Under enforce, an unconfirmed store is never permission to write a live page: anything but the ACE authority
    with its token refuses. observe (the default) and off keep their documented meaning (module docstring, the
    workflow's AEO_SHARED_LOCKS note): the lock is taken and logged where a store is set, a save is never blocked by
    it; the journal's own ceilings and evidence holds (limits._decision, the copy check, target proof) still apply.
    v24: observe refused every write here, so no fixer save, Tier A edit, field write, prune or rollback was sent."""
    if mode() != "enforce":
        return ""
    url, token = settings()
    if url != ACE_AUTHORITY or not token:
        return "The shared ACE lock branch and its access token are not confirmed; analysis only"
    return ""


def active() -> bool:
    """True when a save would take part in the lock (a store is set, or enforce asks for one)."""
    m = mode()
    return m != "off" and (bool(settings()[0]) or m == "enforce")


# ---------------------------------------------------------------- the protocol (ace/locks.py Locker)

@dataclass
class Lock:
    ok: bool
    url: str
    token: int = 0
    scopes: list = field(default_factory=list)
    key: str = ""
    revision: str = ""
    detail: str = ""


class Locker:
    def __init__(self, store, engine=ENGINE, ttl_minutes=TTL_MINUTES, now=_now, sleep=time.sleep):
        self.store, self.engine, self.ttl = store, engine, timedelta(minutes=ttl_minutes)
        self.now, self.sleep = now, sleep

    def _live(self, holder):
        try:
            return bool(holder) and _parse(holder["expires"]) > self.now()
        except (KeyError, ValueError, TypeError):
            return False

    def acquire(self, url, scopes, revision="", key=""):
        k = key_for(url)
        for _ in cas_attempts(self.sleep):
            try:
                record, version = self.store.read(k)
            except Exception as exc:
                return Lock(False, url, detail=f"lock store unreachable: {type(exc).__name__}")
            record = record or {"url": url, "fence": 0, "holders": []}
            live = [h for h in record.get("holders") or [] if self._live(h)]
            for h in live:
                if h.get("engine") == self.engine and key and h.get("key") == key:
                    return Lock(True, url, h["token"], h.get("scopes", []), key, h.get("revision", ""),
                                "already held (same idempotency key)")
            clash = next((h for h in live if set(h.get("scopes") or []) & set(scopes)), None)
            if clash:
                return Lock(False, url, detail=f"locked by {clash.get('engine')} until {clash.get('expires')} "
                                               f"({', '.join(clash.get('scopes') or [])}, token {clash.get('token')})")
            now = self.now()
            fence = int(record.get("fence") or 0) + 1
            holder = {"engine": self.engine, "scopes": sorted(scopes), "token": fence, "key": key,
                      "revision": revision, "acquired": _iso(now), "expires": _iso(now + self.ttl)}
            try:
                if self.store.write(k, {"url": url, "fence": fence, "holders": live + [holder]}, version):
                    return Lock(True, url, fence, sorted(scopes), key, revision)
            except Exception as exc:
                return Lock(False, url, detail=f"lock store unreachable: {type(exc).__name__}")
        return Lock(False, url, detail="lost every compare-and-swap attempt")

    def check(self, lock):
        try:
            record, _ = self.store.read(key_for(lock.url))
        except Exception:
            return False
        return any(self._live(h) and h.get("token") == lock.token and h.get("engine") == self.engine
                   for h in (record or {}).get("holders") or [])

    def release(self, lock):
        if not lock.ok:
            return False
        k = key_for(lock.url)
        for _ in cas_attempts(self.sleep):
            try:
                record, version = self.store.read(k)
            except Exception:
                return False
            holders = (record or {}).get("holders") or []
            if not any(h.get("token") == lock.token for h in holders):
                return False
            kept = [h for h in holders if h.get("token") != lock.token and self._live(h)]
            try:
                if self.store.write(k, {**record, "holders": kept}, version):
                    return True
            except Exception:
                return False
        return False


# ---------------------------------------------------------------- what aeo/wp.py uses around every mutation

_locker: list = [None, None]          # (settings it was built from, Locker | None)
_build = threading.Lock()


def locker():
    s = settings()
    with _build:
        if _locker[0] != s:
            try:
                _locker[1] = Locker(store_from(*s)) if s[0] else None
            except ValueError as e:
                log(f"[locks] shared lock store not used: {e}")
                _locker[1] = None
            _locker[0] = s
        return _locker[1]


class Refused(Exception):
    """enforce mode: no lock, so no save."""


class Deferred(Refused):
    """enforce mode past the run's locked-write cap: not saved now, tried again on the next run (not a refusal)."""


_restore = contextvars.ContextVar("aeo_lock_restore", default=False)
_count = {"writes": 0}
_count_lock = threading.Lock()


class restoring:
    """with restoring(): ... the writes inside restore the engine's own change or carry out an owner undo command."""

    def __enter__(self):
        self._tok = _restore.set(True)
        return self

    def __exit__(self, *exc):
        _restore.reset(self._tok)
        return False


def restoring_now() -> bool:
    """True inside `with restoring()` (an owner undo command, or the engine undoing its own change)."""
    return bool(_restore.get())


def undo(fn):
    """Decorator for the owner undo commands (cli.UNDO_COMMANDS): every write they make is a restore."""
    @functools.wraps(fn)
    def run(*a, **k):
        with restoring():
            return fn(*a, **k)
    return run


def max_writes() -> int:
    """Locked writes a run may take (0: no cap). AEO_LOCKS_MAX_WRITES, else GITHUB_MAX_WRITES on a github:// store."""
    raw = (os.environ.get("AEO_LOCKS_MAX_WRITES") or "").strip()
    if raw.isdigit():
        return int(raw)
    return GITHUB_MAX_WRITES if settings()[0].startswith("github://") else 0


def _unreachable(detail: str) -> bool:
    return str(detail or "").startswith("lock store unreachable")


# ---------------------------------------------------------------- enforce readiness (v21, C30.C: a report, never a switch)

READY_MIN_WRITES = 20      # locked writes observe must have seen take a token from the store
READY_DAYS = 14


def would_block(why: str) -> bool:
    """An observe note (or a refused/deferred line's reason) enforce would have refused for a reason that is not
    another engine's work: the store unreachable or not configured, the address unknown, a lost token or
    compare-and-swap, or a lock this engine itself left behind (a release that failed: enforce refuses the engine's own
    next write to the page until it expires; v21 review). A page "locked by" another engine is what enforce is for."""
    why = str(why or "")
    for head in ("shared write lock: restore not made, ", "shared write lock: "):   # a refused/deferred line's reason
        if why.startswith(head):
            why = why[len(head):]
            break
    return not why.startswith("locked by ") or why.startswith(f"locked by {ENGINE} ")


def readiness(rows: list[dict], url: str = "", token: str = "", current: str = "") -> dict:
    """Whether observe mode has shown that enforce would only refuse what it should, from the write journal's "sent"
    lines (`rows`, the last READY_DAYS days). Never changes the mode: turning enforce on is the owner's repository
    variable AEO_SHARED_LOCKS."""
    sent = [r for r in rows if r.get("phase") == "sent"]
    locked = [r for r in sent if r.get("token")]
    notes = [n for r in sent for n in (r.get("lock_notes") or []) if isinstance(n, dict)]
    observed = [n for n in notes if n.get("kind") == "observe"]
    # v21 review: under enforce a refusal raises before any "sent" line; its "refused" / "deferred" line counts too
    stopped = [{"kind": r.get("phase"), "why": r.get("why")} for r in rows
               if r.get("phase") in ("refused", "deferred") and r.get("hold") in (None, "authority", "shared_fence")]
    blocking = [n for n in observed + stopped if would_block(n.get("why"))]
    conflicts = [n for n in observed + stopped if not would_block(n.get("why"))]
    configured = bool(url) and (bool(token) or not url.startswith("github://"))
    gaps = []
    if not url:
        gaps.append("AEO_LOCKS_URL is not set")
    elif not configured:
        gaps.append("AEO_LOCKS_TOKEN is not set (a github:// store needs it)")
    if len(locked) < READY_MIN_WRITES:
        gaps.append(f"{len(locked)} of {READY_MIN_WRITES} writes took a lock token from the store in {READY_DAYS} days")
    if blocking:
        gaps.append(f"{len(blocking)} write(s) enforce would have refused for no other engine's work "
                    f"(e.g. {blocking[-1].get('why', '')[:80]})")
    return {"mode": current or mode(), "configured": configured, "writes": len(sent), "locked_writes": len(locked),
            "would_block": len(blocking), "conflicts": len(conflicts), "capped": sum(n.get("kind") == "capped" for n in notes),
            "ready": not gaps, "gaps": gaps, "days": READY_DAYS}


def readiness_line(r: dict) -> str:
    head = f"Shared write lock: {r['mode']}"
    if r["mode"] == "enforce":
        return f"{head}; {r['locked_writes']} locked writes, {r['would_block'] + r['conflicts']} refusals in {r['days']} days"
    if r["ready"]:
        return (f"{head}; enforce ready (report only): {r['locked_writes']} locked writes, 0 refusals that would block "
                f"the engine's own writes, {r['conflicts']} other-engine conflicts in {r['days']} days")
    return f"{head}; enforce not ready (report only): " + "; ".join(r["gaps"])


class guard:
    """with guard(url, scopes, expect) as g: ...; g.check() right before the request. Raises Refused (enforce) on
    entry or check when the page is locked by another engine, the token is gone or the store cannot be reached; in
    observe mode only logs. Releases the lock on exit. Off, or no store and not enforce: does nothing."""

    def __init__(self, url, scopes=CONTENT, expect=None, key="", restore=False, required=False):
        self.url, self.scopes, self.expect, self.key = url or "", tuple(scopes), expect, key
        self.m = mode()
        self.lk = locker() if self.m != "off" else None
        self.lock = None
        self.restore = bool(restore or _restore.get())
        self.required = required
        self.notes: list[dict] = []       # what this guard logged (v21, C30.C: journaled on the "sent" line)

    def _n(self, kind, why):
        _note(kind, self.url, why)
        self.notes.append({"kind": kind, "why": str(why)[:200]})

    @property
    def token(self) -> int:
        return self.lock.token if self.lock is not None and self.lock.ok else 0

    def _proceed(self, why):
        """A restore with no usable store: observe semantics (logged, never refused)."""
        self._n("restore", why)
        log(f"[locks] restore of the engine's own write (or an owner undo) goes ahead without the lock: {self.url}: {why}")

    def _block_restore(self, why):
        self._n("restore_blocked", why)
        raise Refused(f"shared write lock: restore not made, {why}; nothing was saved (report it: the engine's "
                      "own change may still be live)")

    @property
    def store_reachable(self) -> bool:
        """The lock store answered this guard (a lock taken, or refused for a reason other than an unreachable store):
        v24 review, the shared site quota is reserved then in observe too."""
        return self.lk is not None and self.lock is not None and (self.lock.ok or not _unreachable(self.lock.detail))

    def _refuse(self, why):
        if self.restore and self.m == "enforce":
            self._n("restore_blocked", why)
            raise Refused(f"shared write lock: restore not made, {why}; nothing was saved (report it: the engine's "
                          "own change may still be live)")
        if self.m == "enforce":
            self._n("refused", why)
            raise Refused(f"shared write lock: {why}; nothing was saved")
        self._n("observe", why)
        log(f"[locks] observe: enforce would not save {self.url}: {why}")

    def __enter__(self):
        if self.required:
            if why := authority_problem():
                self._n("refused", why)
                raise Refused(why)
        if self.m == "off":
            return self
        if self.lk is None:
            if self.m == "enforce":
                why = "enforce is on but no lock store is configured" if not settings()[0] else "the lock store is not usable"
                if self.restore and not self.required:
                    self._proceed(why)
                else:
                    self._refuse(why)
            return self
        if not self.url:
            if self.restore and not self.required:
                self._proceed("the page's address is not known, so its lock cannot be taken")
            else:
                self._refuse("the page's address is not known, so its lock cannot be taken")
            return self
        if not self.restore:
            cap = max_writes()
            with _count_lock:
                over = bool(cap) and _count["writes"] >= cap
                if not over:
                    _count["writes"] += 1
            if over:
                why = f"this run already took {cap} locked writes (AEO_LOCKS_MAX_WRITES; GitHub's secondary write limits)"
                self._n("capped", why)
                if self.m == "enforce":
                    raise Deferred(f"shared write lock: {why}; deferred to the next run, nothing was saved")
                log(f"[locks] observe: {self.url} saved without the lock: {why}")
                self.lk = None
                return self
        rev = revision(self.expect) if self.expect is not None else ""
        self.lock = self.lk.acquire(self.url, list(self.scopes), revision=rev,
                                    key=self.key or f"{ENGINE}:{key_for(self.url)}:{'+'.join(self.scopes)}:{rev[:12]}")
        if not self.lock.ok:
            if self.restore and not self.required and _unreachable(self.lock.detail):
                self._proceed(self.lock.detail)
            elif self.restore and not _unreachable(self.lock.detail):
                # v24 review: in every mode (observe too) a restore never goes over a page another engine holds; only a
                # store that cannot be reached (or none) lets it go ahead (module docstring, Restores)
                self._block_restore(self.lock.detail)
            else:
                self._refuse(self.lock.detail)
        return self

    def _reachable(self) -> bool:
        try:
            self.lk.store.read(key_for(self.url))
            return True
        except Exception:
            return False

    def check(self):
        if self.lk is not None and self.lock is not None and self.lock.ok and not self.lk.check(self.lock):
            reachable = self._reachable()
            if self.restore and not self.required and not reachable:
                self._proceed(f"lock store unreachable at the token check (token {self.lock.token})")
            elif self.restore and reachable:
                self._block_restore(f"token {self.lock.token} is no longer held")
            else:
                self._refuse(f"token {self.lock.token} is no longer held")

    def __exit__(self, *exc):
        if self.lk is not None and self.lock is not None and self.lock.ok:
            try:
                if not self.lk.release(self.lock):
                    log(f"[locks] {self.url}: token {self.lock.token} was not released (it expires by itself)")
            except Exception as e:
                log(f"[locks] {self.url}: release failed ({type(e).__name__}); it expires by itself")
        return False
