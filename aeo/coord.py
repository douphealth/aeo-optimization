"""Coordination with the portfolio's sibling engines, so two engines do not spend the same API quota on the same URL or
save the same post days apart (docs/coordination.md).

What each sibling publishes about its own actions, read-only from its public repository (raw.githubusercontent.com, the
source searchdata.pull_sibling already reads):

  douphealth/amazon-optimization      data/indexnow/<domain>.json  URLs it sent to IndexNow (fingerprints, one batch date)
                                      data/gsc/<domain>/index.csv  URL Inspection, one dated row per URL
                                      data/edits.csv               every WordPress save, dated, with the post id
  douphealth/index-engine             nothing public: its state is a SQLite file on the owner's PC and a login-protected
                                      dashboard. It submits, inspects and edits, so its share is "unknown".
  douphealth/backlink-command-center  public/data/autopilot.json says whether its Bing URL submission and URL Inspection
                                      stages ran; its per-URL record is sealed in its vault, so while they run it is
                                      "unknown".

Every sibling is also asked for data/coord/<domain>.json in this module's schema (SCHEMA), so one that starts
publishing it is read without a code change. This engine writes that file for its own actions (sync, record).

Reading never blocks a run: a sibling that does not answer, answers with an error or is not reached within the run's
time budget is "unknown" for the rest of the run, and a decision then goes ahead and names it. Nothing here is a
ranking signal or a quota fact the data cannot support: decisions only say who already did the same thing, and when.
"""
from __future__ import annotations

import csv
import io
import json
import threading
import time
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit

import requests

from . import store
from .config import exact_key, norm_url

SCHEMA = "portfolio-coord/1"
THIS_REPO = "douphealth/aeo-optimization"
RAW = "https://raw.githubusercontent.com/{repo}/main/{path}"
KEEP_DAYS = 30                 # claims and usage kept in data/coord/<domain>.json
REFRESH_S = 600                # a save's sibling check re-reads a site's sibling files at most this often
TIMEOUT = (5, 20)              # connect, read seconds per sibling file
BUDGET_S = 60.0                # network seconds per run for every sibling file; past it, unread files are unknown
SAVE_BUDGET_S = 30.0           # v18 review: the save checks' own read budget (a site's edit and coord files)
SAVE_TRIES = 2                 # reads of one save-record file per run before it counts as unreadable for the run
MAX_BYTES = 8_000_000          # a sibling file larger than this is not parsed (unknown)
INSPECT_QUOTA = 2000           # URL Inspection calls per property per day, shared by every engine on the property
INSPECT_MARGIN = 50            # (https://developers.google.com/webmaster-tools/limits)
ACTIVE_DAYS = 7                # v20 review: a sibling does a kind on a site only with its own claims or usage of 7 days
# v20 (C29.B): an engine that inspects on the property but whose spend cannot be read is held back as having spent this
# many calls today (index-engine's portfolio_coord.UNKNOWN_HOLDBACK), never as zero
UNKNOWN_HOLDBACK = 100
KINDS = ("bing", "indexnow", "inspect", "edit")
BING_FAMILY = ("bing", "indexnow")   # an IndexNow submission reaches Bing: either one covers the other
OWN_EDIT_RESULTS = ("saved", "live", "unverified", "unconfirmed")   # fixer results that (may have) changed a post
CONSOLIDATE_EDITS = ("merged", "reverted", "restore_failed", "saving", "unmerged", "unmerge_partial", "owner_restored")   # aeo/modules/consolidate.py
DIRECTIONS = ("we_duplicated_them", "they_duplicated_us", "same_day")   # report(): who acted first on a shared address
DERIVED_COVERS = {"bing", "edit"}    # kinds this engine's own records always hold (see _derived)
# v18 (C27.A): a lease is this engine's claim on an address it is about to act on (kind, url or post id, expires),
# written to data/coord/<domain>.json before the save, inspection or submission and dropped once the action is
# recorded. Siblings that publish leases in this schema are honoured until their lease expires.
LEASE_HOURS = 6
# the first run with v17's 7-day sibling checks and modified-date deferral (merged 2026-12-10 15:43 +02:00, after
# that day's morning run): overlaps whose action of this engine is on or after it are counted apart in the report
GATES_SINCE = "2026-12-11"

GROWTHPILOT = "douphealth/growthpilot-ai"
AMAZON = "douphealth/amazon-optimization"
INDEX_ENGINE = "douphealth/index-engine"
BACKLINKS = "douphealth/backlink-command-center"
# remote path -> reader. Paths with {d} are per site; data/edits.csv and autopilot.json are read once per run.
SOURCES = {
    AMAZON: (("data/indexnow/{d}.json", "indexnow"), ("data/gsc/{d}/index.csv", "inspections"),
             ("data/edits.csv", "edits"), ("data/coord/{d}.json", "coord")),
    INDEX_ENGINE: (("data/coord/{d}.json", "coord"),),
    BACKLINKS: (("public/data/autopilot.json", "autopilot"), ("data/coord/{d}.json", "coord")),
}
# What each sibling does that this engine also does (read from their code on 2026-12-03; evidence in
# docs/coordination.md). backlink-command-center's two count only while its autopilot.json says they ran.
ACTS = {AMAZON: {"indexnow", "inspect", "edit"}, INDEX_ENGINE: {"bing", "indexnow", "inspect", "edit"},
        BACKLINKS: {"bing", "inspect"}}
# The day each sibling sent every URL of every site to IndexNow (amazon-optimization: commit 12fb58e6, "Submit all
# nine sites via IndexNow", 2026-11-26; docs/coordination.md). No URL in its IndexNow file was last sent before it,
# so it is the earliest possible day of every send that file records but does not date.
FULL_BATCH = {AMAZON: "2026-11-26"}
NOTES = {
    INDEX_ENGINE: ("publishes data/coord/<domain>.json from its dashboard once its coord-publish workflow has the "
                   "DASHBOARD_URL and ENGINE_TOKEN secrets; until then nothing public to read"),
    BACKLINKS: "per-URL Bing and URL Inspection records sealed in public/data/vault.json",
}
DONE = {"bing": "sent it to Bing's URL Submission API", "indexnow": "sent it to IndexNow (which reaches Bing)",
        "inspect": "inspected it", "edit": "saved this post"}


@dataclass(frozen=True)
class Claim:
    """One action an engine took: `day` is when; with exact False it is only the latest possible day, and `since`
    the earliest ('' when unknown)."""
    repo: str
    kind: str
    url: str
    day: str
    exact: bool = True
    post_id: str = ""
    detail: str = ""
    since: str = ""


@dataclass(frozen=True)
class Decision:
    """go False: an engine (`repo`) already did this on `day`, and `reason` says what. `unknown` names the engines
    that do this too but whose record could not be read: the decision did not account for them."""
    go: bool
    reason: str
    repo: str = ""
    day: str = ""
    unknown: tuple[str, ...] = ()


@dataclass(frozen=True)
class Room:
    """URL Inspection calls left today on a site's property after the calls the readable engines made today, and
    UNKNOWN_HOLDBACK held back for each engine whose spend could not be read (`held`, v20)."""
    left: int
    used: dict = field(default_factory=dict)
    unknown: tuple[str, ...] = ()
    held: int = 0


def _dom(domain: str) -> str:
    return domain.lower().strip().removeprefix("www.")


def _owns(domain: str, url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
    return host == domain or host.endswith("." + domain)


def _day(value) -> str:
    """The ISO day at the start of `value`, or '' when it is not one."""
    v = str(value or "")[:10]
    try:
        date.fromisoformat(v)
        return v
    except ValueError:
        return ""


def _short(repo: str) -> str:
    return repo.rsplit("/", 1)[-1]


def http_get(url: str) -> tuple[int, str]:
    """GET one public file: (HTTP status, text); status 0 when nothing answered."""
    try:
        r = requests.get(url, timeout=TIMEOUT, headers={"User-Agent": "aeo-engine coord (read-only)"})
        return r.status_code, (r.text if r.status_code == 200 else "")
    except requests.RequestException:
        return 0, ""


# ---------------- readers: one per file a sibling publishes (pure, offline-testable) ----------------

def parse_indexnow_state(text: str, repo: str, domain: str, seen: dict) -> tuple[list[Claim], dict]:
    """amazon-optimization's data/indexnow/<domain>.json: {"last_submission": day, "submitted": {url: fingerprint}}.

    The file dates only its newest batch, and that day proves nothing about a given URL: the fingerprint misses small,
    link and schema edits, a control resubmit rewrites last_submission for the whole site, and several batches can run
    between two reads. So no claim is dated (exact False): `day` is the latest possible day of the URL's last send and
    `since` the earliest, '' when unknown.
    - A URL whose fingerprint `seen` (the previous read) already held keeps that read's days.
    - A URL new or changed since the previous read was sent after that read's file: since = its last_submission.
    - On the first read, since = the repo's first full batch for the site (FULL_BATCH), the day every URL in the file
      was sent or later. It is remembered per repo and site in `seen` ('#full_batch').
    Returns the claims and what to remember: {exact_key: [fingerprint, since, day], '#full_batch': day,
    '#last_submission': day}."""
    doc = json.loads(text)
    last, sub = _day(doc.get("last_submission")), doc.get("submitted")
    if not last or not isinstance(sub, dict):
        return [], dict(seen)
    full = _day(seen.get("#full_batch")) or _day(FULL_BATCH.get(repo))
    full = full if full and full <= last else ""
    prev = _day(seen.get("#last_submission"))
    claims, now = [], {"#last_submission": last, **({"#full_batch": full} if full else {})}
    for url, fp in sub.items():
        if not isinstance(url, str) or not _owns(domain, url):
            continue
        k = exact_key(url)
        old = seen.get(k)
        same = isinstance(old, list) and len(old) == 3 and old[0] == fp
        if same and _day(old[2]):
            since, day = _day(old[1]), _day(old[2])          # remembered [fingerprint, since, day]
        elif same and _day(old[1]):
            since, day = full, _day(old[1])                  # an older memory [fingerprint, day, exact]: its day is no proof
        else:
            since, day = prev or full, last                  # new or changed since the previous read, or the first read
        since = since if since and since <= day else ""
        now[k] = [fp, since, day]
        claims.append(Claim(repo, "indexnow", url, day, False, since=since))
    return claims, now


def parse_inspections(text: str, repo: str, domain: str) -> list[Claim]:
    """URL Inspection rows (url, inspected, verdict, ...: searchdata.INDEX_FIELDS, the same columns in amazon-optimization)."""
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        url, day = (r.get("url") or "").strip(), _day(r.get("inspected"))
        if url and day and _owns(domain, url):
            out.append(Claim(repo, "inspect", url, day, detail=(r.get("verdict") or "").strip()))
    return out


def parse_edits(text: str, repo: str, domain: str) -> list[Claim]:
    """amazon-optimization's data/edits.csv: date, site, url, post_id, change, ... one row per WordPress save."""
    out = []
    for r in csv.DictReader(io.StringIO(text)):
        site = _dom(r.get("site") or "")
        url, day, pid = (r.get("url") or "").strip(), _day(r.get("date")), str(r.get("post_id") or "").strip()
        if site == domain and day and (url or pid) and (not url or _owns(domain, url)):
            out.append(Claim(repo, "edit", url, day, post_id=pid, detail=(r.get("change") or "").strip()))
    return out


def _ts(value) -> datetime | None:
    try:
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def parse_leases(doc: dict, repo: str, domain: str, now: datetime) -> list[dict]:
    """The unexpired leases of a coord file in this schema: [{repo, kind, url, post_id, expires}]. A lease without a
    readable expiry is ignored (it cannot be told from a stale one)."""
    out = []
    for l in doc.get("leases") or [] if isinstance(doc, dict) else []:
        if not isinstance(l, dict) or l.get("kind") not in KINDS:
            continue
        url, pid, exp = str(l.get("url") or ""), str(l.get("post_id") or ""), _ts(l.get("expires"))
        if exp is None or exp <= now or not (url or pid) or (url and not _owns(domain, url)):
            continue
        out.append({"repo": repo, "kind": l["kind"], "url": url, "post_id": pid, "expires": exp.isoformat(timespec="seconds")})
    return out


def parse_coord(text: str, repo: str, domain: str) -> tuple[list[Claim], set[str], dict]:
    """A data/coord/<domain>.json in this module's schema: (claims, kinds it covers, usage {kind: {day: n}})."""
    doc = json.loads(text)
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA or _dom(str(doc.get("domain") or "")) != domain:
        return [], set(), {}
    out = []
    for c in doc.get("claims") or []:
        if not isinstance(c, dict):
            continue
        kind, url, day, pid = c.get("kind"), str(c.get("url") or ""), _day(c.get("day")), str(c.get("post_id") or "")
        if kind in KINDS and day and (url or pid) and (not url or _owns(domain, url)):
            out.append(Claim(repo, kind, url, day, bool(c.get("exact", True)), pid, str(c.get("detail") or "")))
    usage = doc.get("usage") if isinstance(doc.get("usage"), dict) else {}
    return out, set(doc.get("covers") or []) & set(KINDS), usage


def parse_autopilot(text: str, domain: str) -> tuple[set[str], str]:
    """backlink-command-center's public/data/autopilot.json: which of its quota-spending stages ran (bing_submit: Bing
    URL submission, index_monitor: URL Inspection) and how many internal-link suggestions it lists for the site (for
    the owner: it has no WordPress login). A stage that ran, even one that failed, may have spent quota."""
    doc = json.loads(text)
    stages = doc.get("stages") if isinstance(doc.get("stages"), dict) else {}
    active, notes = set(), []
    for stage, kind, label in (("bing_submit", "bing", "Bing URL submission"), ("index_monitor", "inspect", "URL Inspection")):
        st = stages.get(stage) if isinstance(stages.get(stage), dict) else {}
        if st.get("ok") is not None and not st.get("skipped"):
            active.add(kind)
            notes.append(f"{label} ran")
        else:
            notes.append(f"{label} off" + (f" ({st['skipped']})" if st.get("skipped") else ""))
    links = sum(1 for x in doc.get("internal_links") or [] if isinstance(x, dict) and _dom(str(x.get("site") or "")) == domain)
    if links:
        notes.append(f"{links} internal-link suggestions for the owner")
    return active, "; ".join(notes) + f" (autopilot.json of {_day(doc.get('generated_at')) or '?'})"


# ---------------- this engine's own claims ----------------

def own_path(domain: str):
    return store.data("coord", f"{_dom(domain)}.json")


def seen_path(domain: str):
    return store.data("coord", "seen", f"{_dom(domain)}.json")


def _derived(domain: str) -> list[dict]:
    """Dated actions this engine's own records already hold: Bing submissions (aeo/modules/bing.py, latest per URL),
    WordPress saves by the fixer (data/fixes) and published refreshes (data/refresh)."""
    out = []
    p = store.data("bing", "submitted", f"{domain}.csv")
    if p.exists():
        with p.open(newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r.get("url") and _day(r.get("submitted")):
                    out.append({"kind": "bing", "url": r["url"], "day": _day(r["submitted"]), "detail": "Bing URL Submission API"})
    for r in store.read_json(store.data("fixes", f"{domain}.json"), []) or []:
        if isinstance(r, dict) and r.get("result") in OWN_EDIT_RESULTS and (r.get("url") or r.get("post_id")) and _day(r.get("date")):
            out.append({"kind": "edit", "url": r.get("url") or "", "day": _day(r["date"]), "post_id": str(r.get("post_id") or ""),
                        "detail": str(r.get("fix") or "")})
    for r in (store.read_json(store.data("refresh", f"{domain}.json"), {}) or {}).get("items") or []:
        res = r.get("result") if isinstance(r, dict) and isinstance(r.get("result"), dict) else {}
        if r.get("status") == "published" and res.get("saved") is not False and _day(res.get("date")) and (r.get("url") or r.get("post_id")):
            out.append({"kind": "edit", "url": r.get("url") or "", "day": _day(res["date"]), "post_id": str(r.get("post_id") or ""),
                        "detail": "refresh"})
    from .modules.consolidate import keeper_save_days
    for r in store.read_json(store.data("consolidate", f"{domain}.json"), []) or []:   # merges: each keeper save
        k = r.get("keeper") if isinstance(r, dict) and isinstance(r.get("keeper"), dict) else {}
        if r.get("result") in CONSOLIDATE_EDITS and k.get("url"):
            for d in keeper_save_days(r):     # the merge, its undo, a later unmerge: each on its own day
                out.append({"kind": "edit", "url": k["url"], "day": _day(d), "post_id": str(k.get("post_id") or ""),
                            "detail": "consolidate"})
    return out


def _ckey(c: dict) -> tuple[str, str]:
    return c["kind"], (exact_key(c["url"]) if c.get("url") else f"post:{c.get('post_id', '')}")


def _merge(rows: list[dict], today: date) -> list[dict]:
    """Newest claim per (kind, exact URL or post), none older than KEEP_DAYS, in a stable order."""
    since = str(today - timedelta(days=KEEP_DAYS))
    best: dict[tuple, dict] = {}
    for c in rows:
        if c.get("kind") in KINDS and _day(c.get("day")) and c["day"] >= since and (c.get("url") or c.get("post_id")):
            k = _ckey(c)
            if k not in best or c["day"] >= best[k]["day"]:
                best[k] = {f: c[f] for f in ("kind", "url", "day", "post_id", "detail") if c.get(f)}
    return sorted(best.values(), key=lambda c: (c["kind"], c.get("url", ""), c.get("post_id", "")))


def _dump(doc: dict) -> str:
    """Valid JSON with one header field and one claim per line: small git diffs for siblings and reviewers."""
    head = ",\n".join(f" {json.dumps(k)}: {json.dumps(v, ensure_ascii=False, separators=(',', ':'), sort_keys=True)}"
                      for k, v in doc.items() if k != "claims")
    rows = ",\n".join("  " + json.dumps(c, ensure_ascii=False, separators=(",", ":")) for c in doc["claims"])
    return "{\n" + head + ',\n "claims": [\n' + rows + ("\n" if rows else "") + " ]\n}\n"


class Coord:
    """Sibling claims for this run (read once per site and cached), this engine's own claims, and the decisions."""

    def __init__(self, fetch=None, today: date | None = None, log=print, budget_s: float = BUDGET_S,
                 repo: str = THIS_REPO, sources: dict | None = None):
        self.fetch = fetch or http_get
        self.today = today or date.today()
        self.log = log
        self.repo = repo
        self.budget_s = budget_s
        import os
        self.sources = SOURCES if sources is None else sources
        # Opt in only once GrowthPilot publishes portfolio-coord/1 records.
        if sources is None and os.getenv("AEO_GROWTHPILOT_COORD") == "1":
            self.sources = {**SOURCES, GROWTHPILOT: (("data/coord/{d}.json", "coord"),)}
        self._spent = 0.0
        self._files: dict[str, str] = {}
        self._down: dict[str, str] = {}          # repo -> why it is unknown for the rest of the run
        self._file_fail: dict[str, tuple[int, str]] = {}   # url -> (failed reads this run, why): per file, never per repo
        self._save_spent = 0.0
        self._siblings: dict[str, list[Claim]] = {}
        self._status: dict[str, dict] = {}
        self._usage: dict[str, dict] = {}         # domain -> repo -> usage a sibling's coord file published
        self._seen: dict[str, dict] = {}          # domain -> repo -> {exact_key: [fingerprint, since, day], '#full_batch': day, ...}
        self._own: dict[str, dict] = {}
        # Source list identity ties each index to the current ledger snapshot, not to the run's clock.
        self._sibling_urls: dict[str, tuple[list[Claim], list[dict] | None, dict, dict]] = {}
        self._own_urls: dict[str, tuple[list[dict], dict]] = {}
        self._dated: dict[str, set] = {}          # domain -> every dated action of this engine read or recorded this run
        self._lock = threading.RLock()
        self._started = time.monotonic()
        self._refreshed: dict[str, float] = {}    # domain -> when refresh() last re-read its sibling files
        self._leases: dict[str, list[dict]] = {}  # domain -> the siblings' unexpired leases (v18)
        self._updated: dict[str, dict] = {}       # domain -> repo -> the `updated` day of its coord file (v20)
        self._reserved: dict[tuple, int] = {}     # (domain, kind, day) -> calls reserved and not yet settled (v20)
        self.clock = lambda: datetime.now(timezone.utc)

    # ---- reading the siblings ----

    def _get(self, repo: str, path: str, save: bool = False) -> str | None:
        """The file's text, '' when the sibling does not publish it (404), None when it could not be read. A failed
        read opens the repo's circuit for ordinary reads; a save check (`save`) reads its own files past that circuit,
        on its own budget, up to SAVE_TRIES times a run per file (v18 review)."""
        url = RAW.format(repo=repo, path=path)
        if url in self._files:
            return self._files[url]
        if save:
            if self._file_fail.get(url, (0, ""))[0] >= SAVE_TRIES or self._save_spent >= SAVE_BUDGET_S:
                return None
        else:
            if repo in self._down or url in self._file_fail:
                return None
            if self._spent >= self.budget_s:
                self._down[repo] = f"the {self.budget_s:.0f} s budget for sibling reads was used"
                return None
        began = time.monotonic()
        try:
            status, text = self.fetch(url)
        except Exception as exc:   # an injected fetcher failing must not stop a run either
            status, text = 0, f"{type(exc).__name__}"
        if save:
            self._save_spent += time.monotonic() - began
        else:
            self._spent += time.monotonic() - began
        if status == 200 and len(text) > MAX_BYTES and path.endswith("edits.csv"):
            # an append-only save log: its newest rows are at the end, so a too-large file is read from its tail
            head, _, _ = text.partition("\n")
            text = head + "\n" + text[-MAX_BYTES:].partition("\n")[2]
        if status == 200 and len(text) <= MAX_BYTES:
            self._files[url] = text
            self._file_fail.pop(url, None)
        elif status == 404:
            self._files[url] = ""
            self._file_fail.pop(url, None)
        else:
            why = "file too large" if status == 200 else (f"HTTP {status}" if status else "no answer")
            n = self._file_fail.get(url, (0, ""))[0] + 1
            self._file_fail[url] = (n, why)
            if not save:
                self._down[repo] = why
            self.log(f"coord: {repo} {path} unreadable ({why})" + ("" if save else "; repo unknown for ordinary reads"))
            return None
        return self._files[url]

    def save_record_failures(self, domain: str) -> list[tuple[str, str]]:
        """[(repo, why)] for the siblings that save posts and whose save record for this site (their edit feed and coord
        file) could not be read this run, after the save check's own reads (v18 review: per file and per site, never
        because another file of the repo failed)."""
        domain, out, changed = _dom(domain), [], False
        for repo, sources in self.sources.items():
            if "edit" not in ACTS.get(repo, ()):
                continue
            for tmpl, how in sources:
                if how not in ("edits", "coord"):
                    continue
                path = tmpl.format(d=domain)
                url = RAW.format(repo=repo, path=path)
                fresh = url not in self._files
                text = self._get(repo, path, save=True)
                if text is None:
                    out.append((repo, f"{path}: {self._file_fail.get(url, (0, 'unreadable'))[1]}"))
                elif fresh:
                    changed = True
        if changed:                       # a file read only now: the site's claims are read again from the cache
            with self._lock:
                self._siblings.pop(domain, None)
        return out

    def siblings(self, domain: str) -> list[Claim]:
        domain = _dom(domain)
        with self._lock:
            if domain not in self._siblings:
                self._siblings[domain] = self._read(domain)
            return self._siblings[domain]

    def _read(self, domain: str) -> list[Claim]:
        seen_old = _read_seen(domain)
        claims, status = [], {}
        self._seen[domain], self._usage[domain], self._leases[domain] = {}, {}, []
        self._updated[domain] = {}
        for repo, sources in self.sources.items():
            covers, acts, got, failed = set(), set(ACTS.get(repo, ())), [], ""
            if repo == GROWTHPILOT:
                acts.add("edit")
            note = NOTES.get(repo, "")
            for tmpl, how in sources:
                text = self._get(repo, tmpl.format(d=domain))
                if text is None:
                    failed = self._down.get(repo, "unreadable")
                    continue
                if not text:
                    continue
                try:
                    if how == "indexnow":
                        cl, self._seen[domain][repo] = parse_indexnow_state(text, repo, domain, seen_old.get(repo) or {})
                        covers.add("indexnow")
                    elif how == "inspections":
                        cl = parse_inspections(text, repo, domain)
                        covers.add("inspect")
                    elif how == "edits":
                        cl = parse_edits(text, repo, domain)
                        covers.add("edit")
                    elif how == "coord":
                        cl, cov, usage = parse_coord(text, repo, domain)
                        if repo == GROWTHPILOT and "edit" not in cov:
                            failed = "no edit coverage"
                        covers |= cov
                        self._usage[domain][repo] = usage
                        doc = json.loads(text)
                        self._leases[domain] += parse_leases(doc, repo, domain, self.clock())
                        if cov and isinstance(doc, dict):
                            self._updated[domain][repo] = _day(doc.get("updated"))
                    else:
                        acts, note = parse_autopilot(text, domain)
                        cl = []
                except (ValueError, TypeError, AttributeError, KeyError, csv.Error) as exc:
                    failed = f"{tmpl.format(d=domain)} unreadable ({type(exc).__name__})"
                    self.log(f"coord: {repo} {failed}")
                    continue
                got += cl
            if repo == GROWTHPILOT and not covers:
                failed = "GrowthPilot enabled but no claims file"
            claims += got
            status[repo] = {"state": "unknown" if failed else ("ok" if covers else "none"), "claims": len(got),
                            "covers": sorted(covers), "acts": sorted(acts), "note": failed or note,
                            "updated": (self._updated.get(domain) or {}).get(repo, "")}
        self._status[domain] = status
        return claims

    def status(self, domain: str) -> dict:
        self.siblings(domain)
        return self._status[_dom(domain)]

    def fresh(self, domain: str, repo: str, kind: str, days: int, today: date | None = None,
              active_days: int = ACTIVE_DAYS) -> tuple[bool, str]:
        """v20 (C29.B): (True, why) when `repo`'s own coord file for the site was read this run, covers `kind`, is at
        most `days` old AND holds that kind's own work on this site (a claim or usage) within `active_days`; else
        (False, why). `covers` and `updated` alone are no evidence: index-engine's exporter writes `covers` as one
        constant list for every site and `updated` as the day it built the file (engine/portfolio_coord.py @ 15c6b85)."""
        st = self.status(domain).get(repo)
        short = _short(repo)
        if st is None:
            return False, f"{short} is not read by this engine"
        if st["state"] == "unknown":
            return False, f"{short}'s claims are unreadable this run ({st.get('note') or 'no answer'})"
        upd = (self._updated.get(_dom(domain)) or {}).get(repo, "")
        if not upd:
            return False, f"{short} publishes no claims file for {_dom(domain)}"
        if kind not in st["covers"]:
            return False, f"{short}'s claims (updated {upd}) do not cover {kind}"
        age = ((today or self.today) - date.fromisoformat(upd)).days
        if age > days:
            return False, f"{short}'s claims are stale (updated {upd}, {age} days ago; fresh means {days} or fewer)"
        t = today or self.today
        since = str(t - timedelta(days=active_days))
        did = [c for c in self.siblings(domain) if c.repo == repo and c.kind == kind and c.day >= since]
        used = ((self._usage.get(_dom(domain)) or {}).get(repo) or {}).get(kind)
        spent = sum(int(n) for d, n in (used.items() if isinstance(used, dict) else ())
                    if isinstance(n, int) and n > 0 and _day(d) and str(d) >= since)
        if not did and not spent:
            return False, (f"{short}'s claims (updated {upd}) hold no {kind} work on {_dom(domain)} in the last "
                           f"{active_days} days")
        return True, (f"{short} did {kind} work on {_dom(domain)} in the last {active_days} days "
                      f"({len(did)} claim(s), {spent} call(s); file updated {upd})")

    def touched_by(self, domain: str, repo: str, kinds, days: int, today: date | None = None) -> set[str]:
        """v20 (C29.C): norm_url of every address `repo` claimed one of `kinds` on within `days` days, or holds an
        unexpired lease on (any kind), on this site."""
        since = str((today or self.today) - timedelta(days=days))
        kinds = set(kinds)
        out = {norm_url(c.url) for c in self.siblings(domain) if c.repo == repo and c.kind in kinds and c.url and c.day >= since}
        now = self.clock()
        out |= {norm_url(l["url"]) for l in self._leases.get(_dom(domain)) or []
                if l["repo"] == repo and l.get("url") and (t := _ts(l["expires"])) and t > now}
        return out

    def unknown(self, domain: str, kinds) -> list[str]:
        """Siblings that do one of `kinds` on this site but whose record of it could not be read."""
        kinds = set(kinds)
        return [repo for repo, st in self.status(domain).items() if (set(st["acts"]) & kinds) - set(st["covers"])]

    # ---- this engine's own claims ----

    def _own_doc(self, domain: str) -> dict:
        domain = _dom(domain)
        with self._lock:
            if domain not in self._own:
                old = store.read_json(own_path(domain), {}) or {}
                if not isinstance(old, dict) or old.get("schema") != SCHEMA:
                    old = {}
                rows = [c for c in old.get("claims") or [] if isinstance(c, dict)] + _derived(domain)
                self._keep_dated(domain, rows)
                self._own[domain] = {
                    "schema": SCHEMA, "repo": self.repo, "domain": domain, "updated": str(old.get("updated") or ""),
                    "keep_days": KEEP_DAYS, "acts": list(KINDS),
                    "covers": sorted((set(old.get("covers") or []) & set(KINDS)) | DERIVED_COVERS),
                    "usage": old.get("usage") if isinstance(old.get("usage"), dict) else {},
                    "leases": [l for l in old.get("leases") or [] if isinstance(l, dict)],
                    "claims": _merge(rows, self.today)}
            return self._own[domain]

    def _keep_dated(self, domain: str, rows: list[dict]) -> None:
        """Keep every dated action, before the claims file merges them to the newest per address (report needs all)."""
        keep = self._dated.setdefault(domain, set())
        for c in rows:
            day = _day(c.get("day"))
            if c.get("kind") in KINDS and day and (c.get("url") or c.get("post_id")):
                keep.add(Claim(self.repo, c["kind"], str(c.get("url") or ""), day, True, str(c.get("post_id") or "")))

    def own(self, domain: str) -> list[Claim]:
        return [Claim(self.repo, c["kind"], c.get("url", ""), c["day"], True, c.get("post_id", ""), c.get("detail", ""))
                for c in self._own_doc(domain)["claims"]]

    def _write_own(self, domain: str, doc: dict, today: date) -> None:
        since = str(today - timedelta(days=KEEP_DAYS))
        self._own_urls.pop(domain, None)
        doc["claims"] = _merge(doc["claims"], today)
        counted = Counter((c["kind"], c["day"]) for c in doc["claims"])
        usage = {}
        for kind in KINDS:
            days = {d: int(n) for d, n in (doc["usage"].get(kind) or {}).items() if _day(d) and d >= since and isinstance(n, int)}
            for (k, d), n in counted.items():
                if k == kind:
                    days[d] = max(days.get(d, 0), n)
            if days:
                usage[kind] = dict(sorted(days.items()))
        doc["usage"], doc["updated"] = usage, str(today)
        now = self.clock()
        doc["leases"] = sorted((l for l in doc.get("leases") or [] if (t := _ts(l.get("expires"))) and t > now),
                               key=lambda l: (l.get("kind", ""), l.get("url", ""), l.get("post_id", "")))
        with store.LOCK:       # atomic: a sibling (or a reader of this run) never sees half a file
            p = own_path(domain)
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_name(p.name + ".tmp")
            tmp.write_text(_dump(doc), encoding="utf-8")
            tmp.replace(p)

    # ---- leases (v18, C27.A) ----

    def lease(self, domain: str, kind: str, items, hours: float = LEASE_HOURS) -> int:
        """Claim addresses this engine is about to act on (`items`: URLs or {url, post_id}), written to the published
        coord file before the action; record() drops them once the action is done, and they expire on their own."""
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        exp = (self.clock() + timedelta(hours=hours)).isoformat(timespec="seconds")
        rows = []
        for it in items:
            it = {"url": it} if isinstance(it, str) else dict(it)
            url, pid = str(it.get("url") or "").strip(), str(it.get("post_id") or "").strip()
            if url or pid:
                rows.append({k: v for k, v in (("kind", kind), ("url", url), ("post_id", pid), ("engine", self.repo),
                                                ("expires", exp)) if v})
        if not rows:
            return 0
        with self._lock:
            doc = self._own_doc(domain)
            keys = {(r["kind"], r.get("url", ""), r.get("post_id", "")) for r in rows}
            doc["leases"] = [l for l in doc.get("leases") or [] if (l.get("kind"), l.get("url", ""), l.get("post_id", "")) not in keys] + rows
            self._write_own(_dom(domain), doc, self.today)
        return len(rows)

    def _release(self, doc: dict, kind: str, rows: list[dict]) -> None:
        done = {(kind, r.get("url", "")) for r in rows} | {(kind, "post:" + r["post_id"]) for r in rows if r.get("post_id")}
        doc["leases"] = [l for l in doc.get("leases") or [] if (l.get("kind"), l.get("url", "")) not in done
                         and not (l.get("post_id") and (l.get("kind"), "post:" + str(l["post_id"])) in done)]

    def sibling_lease(self, domain: str, kinds, match) -> dict | None:
        """A sibling's unexpired lease on an address `match` accepts, for one of `kinds` (the latest to expire)."""
        self.siblings(domain)
        return self._live_lease(self._leases.get(_dom(domain)) or (), kinds, match)

    def _live_lease(self, leases, kinds, match=None) -> dict | None:
        now = self.clock()
        return max((l for l in leases if l["kind"] in kinds and (t := _ts(l["expires"])) and t > now
                    and (match is None or match(Claim(l["repo"], l["kind"], l["url"], str(self.today), True,
                                                      l["post_id"])))),
                   key=lambda l: l["expires"], default=None)

    def reserve(self, domain: str, kind: str, n: int, day: date | str | None = None) -> dict:
        """v20 (C29.B): count `n` calls of `kind` as spent today BEFORE they are made, in the published usage (siblings
        read it before they spend the shared quota). Every attempt counts, a failed one or a retry included; settle()
        gives back only the calls never attempted. A run that dies in between leaves them counted (fail safe)."""
        day = _day(day or self.today)
        n = max(0, int(n))
        if kind not in KINDS or not day or not n:
            return {"kind": kind, "day": day, "n": 0}
        with self._lock:
            doc = self._own_doc(domain)
            used = doc["usage"].setdefault(kind, {})
            used[day] = int(used.get(day, 0)) + n
            key = (_dom(domain), kind, day)
            self._reserved[key] = self._reserved.get(key, 0) + n
            self._write_own(_dom(domain), doc, date.fromisoformat(day))
        return {"kind": kind, "day": day, "n": n}

    def settle(self, domain: str, res: dict, attempted: int) -> int:
        """Give back the reserved calls that were never attempted (`res` from reserve). Returns the calls counted."""
        n, kind, day = int(res.get("n") or 0), res.get("kind"), res.get("day")
        if not n:
            return 0
        attempted = max(0, min(int(attempted), n))
        with self._lock:
            doc = self._own_doc(domain)
            used = doc["usage"].setdefault(kind, {})
            used[day] = max(0, int(used.get(day, 0)) - (n - attempted))
            key = (_dom(domain), kind, day)
            self._reserved[key] = max(0, self._reserved.get(key, 0) - n)
            self._write_own(_dom(domain), doc, date.fromisoformat(day))
        return attempted

    def record(self, domain: str, kind: str, items, day: date | str | None = None, usage: bool = True) -> int:
        """Add actions this engine just took to data/coord/<domain>.json (no network). `items`: URLs, or dicts with
        url, post_id and detail. Usage counts every call, so a URL done twice in a day counts twice; `usage` False
        when the calls were already counted by reserve()."""
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        day = _day(day or self.today)
        if not day:
            raise ValueError("day must be a date or YYYY-MM-DD")
        rows = []
        for it in items:
            it = {"url": it} if isinstance(it, str) else dict(it)
            url, pid = str(it.get("url") or "").strip(), str(it.get("post_id") or "").strip()
            if url or pid:
                rows.append({k: v for k, v in (("kind", kind), ("url", url), ("day", day), ("post_id", pid),
                                                ("detail", str(it.get("detail") or ""))) if v})
        if not rows:
            return 0
        with self._lock:
            doc = self._own_doc(domain)
            self._keep_dated(_dom(domain), rows)
            doc["claims"] += rows
            self._release(doc, kind, rows)
            if usage:
                used = doc["usage"].setdefault(kind, {})
                used[day] = int(used.get(day, 0)) + len(rows)
            doc["covers"] = sorted(set(doc["covers"]) | {kind})
            self._write_own(_dom(domain), doc, date.fromisoformat(day))
        return len(rows)

    def sync(self, domain: str, today: date | None = None) -> dict:
        """Rewrite data/coord/<domain>.json from this engine's records, and remember the siblings' IndexNow
        fingerprints (data/coord/seen/<domain>.json) so the next read can date their new submissions."""
        domain, today = _dom(domain), today or self.today
        with self._lock:
            self._own.pop(domain, None)
            doc = self._own_doc(domain)
            self._write_own(domain, doc, today)
            self.siblings(domain)
            fresh = self._seen.get(domain) or {}
            if fresh:
                merged = {**_read_seen(domain), **fresh}
                store.write_rows(seen_path(domain), {f"{repo} {k}": v for repo in sorted(merged) for k, v in sorted(merged[repo].items())})
        return doc

    # ---- decisions ----

    def _exact_url_rows(self, domain: str, key: str, include_self: bool) -> tuple[tuple, tuple]:
        """A narrow snapshot for quota checks; preserve sibling-before-own and within-ledger order."""
        with self._lock:
            rows = self.siblings(domain)
            leases = self._leases.get(domain)
            cached = self._sibling_urls.get(domain)
            if cached is None or cached[0] is not rows or cached[1] is not leases:
                by_url, leases_by_url = defaultdict(list), defaultdict(list)
                for c in rows:
                    if c.url:
                        by_url[exact_key(c.url)].append(c)
                for l in leases or ():
                    if l["url"]:
                        leases_by_url[exact_key(l["url"])].append(l)
                cached = self._sibling_urls[domain] = (rows, leases, by_url, leases_by_url)
            pool = tuple(cached[2].get(key, ()))
            if include_self:
                own = self._own_doc(domain)["claims"]
                own_cached = self._own_urls.get(domain)
                if own_cached is None or own_cached[0] is not own:
                    by_url = defaultdict(list)
                    for c in self.own(domain):
                        if c.url:
                            by_url[exact_key(c.url)].append(c)
                    own_cached = self._own_urls[domain] = (own, by_url)
                pool += tuple(own_cached[1].get(key, ()))
            return pool, tuple(cached[3].get(key, ()))

    def _decide(self, domain: str, kinds: tuple, match, days: int, today, changed, include_self: bool,
                *, exact_url_key: str | None = None) -> Decision:
        today = today or self.today
        since, changed = str(today - timedelta(days=days)), _day(changed)
        if exact_url_key is None:
            pool = self.siblings(domain) + (self.own(domain) if include_self else [])
            lease = self.sibling_lease(domain, kinds, match)
        else:
            pool, leases = self._exact_url_rows(domain, exact_url_key, include_self)
            lease = self._live_lease(leases, kinds)
        if lease:
            return Decision(False, f"{_short(lease['repo'])} holds a lease on it until {lease['expires']} ({lease['kind']}): "
                                   "it is acting on it now", lease["repo"], str(today), tuple(self.unknown(domain, kinds)))
        hold = None
        for c in pool:
            if c.kind not in kinds or (exact_url_key is None and not match(c)):
                continue
            if c.exact:
                if c.day < since or (changed and c.day < changed):
                    continue  # outside the window, or done before the page last changed
            elif not (changed and c.since and c.since >= since and changed < c.since):
                continue      # undated: it holds only when its earliest possible day is inside the window and after
                              # the page's last change; its latest possible day (c.day) proves nothing for this URL
            if hold is None or c.day > hold.day:
                hold = c
        unknown = tuple(self.unknown(domain, kinds))
        if hold:
            who = "this engine" if hold.repo == self.repo else _short(hold.repo)
            span = f"on {hold.day}" if hold.since == hold.day else f"between {hold.since} and {hold.day}"
            when = f"on {hold.day}" if hold.exact else f"{span} (est.: its file dates batches, not URLs)"
            return Decision(False, f"{who} {DONE[hold.kind]} {when}" + (f" ({hold.detail})" if hold.detail else ""),
                            hold.repo, hold.day, unknown)
        tail = f"; not readable this run: {', '.join(_short(r) for r in unknown)}" if unknown else ""
        what = {"edit": "saved this post", "inspect": "inspected it", "indexnow": "sent it to IndexNow"}.get(
            kinds[0], "sent it to Bing or IndexNow")
        return Decision(True, f"no engine {what} in the last {days} days" + (f" since it changed on {changed}" if changed else "") + tail,
                        unknown=unknown)

    def should_submit(self, domain: str, url: str, kind: str = "bing", days: int = 30, changed=None,
                      today: date | None = None, include_self: bool = True) -> Decision:
        """May this engine send `url` to Bing's URL Submission API (kind "bing") or to IndexNow? Not when an engine
        sent it within `days` and after `changed` (the page's last modified day; pass it, or a resend after a change
        is held too): to IndexNow, for kind "indexnow"; to either, for kind "bing", since IndexNow reaches Bing (the
        reverse does not hold: IndexNow also reaches Yandex, Seznam, Naver and Yep). Sends that ask Bing to recrawl a
        URL it failed to fetch should not ask this."""
        if kind not in BING_FAMILY:
            raise ValueError(f"kind must be one of {BING_FAMILY}")
        k = exact_key(url)
        kinds = BING_FAMILY if kind == "bing" else ("indexnow",)
        return self._decide(_dom(domain), kinds, None, days, today, changed, include_self, exact_url_key=k)

    def should_inspect(self, domain: str, url: str, days: int = 7, changed=None, today: date | None = None,
                       include_self: bool = True) -> Decision:
        """May this engine spend a URL Inspection call on `url`? Not when an engine inspected it within `days` (and
        after `changed`, when given)."""
        k = exact_key(url)
        return self._decide(_dom(domain), ("inspect",), None, days, today, changed, include_self, exact_url_key=k)

    def post_recently_edited(self, domain: str, url_or_post_id, days: int = 3, today: date | None = None,
                             include_self: bool = False) -> Decision:
        """Did another engine save this post (URL, or WordPress post id) within `days`? go False: it did, wait; the
        reason names the engine, the day and the change. This engine's own saves count only with include_self."""
        ref = str(url_or_post_id).strip()
        if ref.isdigit():
            match = lambda c: c.post_id == ref   # noqa: E731
        else:
            k = norm_url(ref)
            match = lambda c: bool(c.url) and norm_url(c.url) == k   # noqa: E731
        self.siblings(domain)
        down = self.save_record_failures(domain)
        d = self._decide(_dom(domain), ("edit",), match, days, today, None, include_self)
        if d.go and down:
            # v18 (C27.A), fail closed: this site's save record of a sibling that saves posts could not be read
            # (after the save check's own retries): it may have saved the post, so the save waits
            why = "; ".join(f"{_short(r)} {w}" for r, w in down)
            return Decision(False, f"a sibling's save record could not be read this run ({why}): the save waits (fail closed)",
                            down[0][0], "", d.unknown)
        return d

    def refresh(self, domain: str) -> bool:
        """Read the siblings' files for this site again (v17, C26.G: the feed a save checks must be newer than the
        plan), at most once every REFRESH_S seconds per site and within the run's read budget. True when re-read."""
        domain = _dom(domain)
        with self._lock:
            last = self._refreshed.get(domain, self._started)
            if time.monotonic() - last < REFRESH_S:
                return False
            for repo, srcs in self.sources.items():
                for tmpl, _ in srcs:
                    url = RAW.format(repo=repo, path=tmpl.format(d=domain))
                    self._files.pop(url, None)
                    self._file_fail.pop(url, None)         # v18 review: a refresh retries what failed
                self._down.pop(repo, None)
            self._siblings.pop(domain, None)
            self._refreshed[domain] = time.monotonic()
        self.siblings(domain)
        return True

    def edited_since_plan(self, domain: str, url: str, post_id, planned_modified: str, fresh_modified: str,
                          today: date | None = None) -> str:
        """Optimistic concurrency before a save (v17, C26.G): why the save must wait, or "". The post's modified
        date moved between the plan and the save's own re-read (someone saved it meanwhile), or a sibling engine's
        edit feed, read again now, records a save of it today. A wait is never a verdict: planned again next run."""
        today = today or self.today
        moved = bool(planned_modified and fresh_modified and str(planned_modified) != str(fresh_modified))
        self.refresh(domain)
        sib = ""
        for ref in ([str(post_id)] if post_id else []) + ([url] if url else []):
            d = self.post_recently_edited(domain, ref, days=0, today=today)
            if not d.go:
                sib = d.reason
                break
        if not (moved or sib):
            return ""
        parts = []
        if moved:
            parts.append(f"the post changed since this run planned it (modified {planned_modified} -> {fresh_modified})")
        if sib:
            parts.append(sib)
        return "held for sibling: " + "; ".join(parts) + "; planned again on a later run"

    def sibling_edits(self, domain: str) -> dict[str, list[tuple[str, str]]]:
        """norm_url -> [(day, repo)] of the siblings' dated post saves on this site (for impact's confounders)."""
        out: dict[str, list[tuple[str, str]]] = {}
        for c in self.siblings(domain):
            if c.kind == "edit" and c.url and c.exact:
                out.setdefault(norm_url(c.url), []).append((c.day, c.repo))
        return out

    def inspect_room(self, domain: str, today: date | None = None, limit: int = INSPECT_QUOTA,
                     margin: int = INSPECT_MARGIN) -> Room:
        """URL Inspection calls left today on this site's property: Google's 2,000 a day per property is shared by
        every engine using it. Subtracts what the readable siblings and this engine spent today; engines in
        `unknown` inspect too but publish nothing readable, so their share is not subtracted. Google counts the day
        in Pacific time; the engines date their rows in their own time zone, so this is est."""
        domain, day = _dom(domain), str(today or self.today)
        used = Counter(c.repo for c in self.siblings(domain) if c.kind == "inspect" and c.day == day)
        for repo, usage in (self._usage.get(domain) or {}).items():
            n = (usage.get("inspect") or {}).get(day) if isinstance(usage.get("inspect"), dict) else None
            if isinstance(n, int):
                used[repo] = max(used[repo], n)
        mine = max(int((self._own_doc(domain)["usage"].get("inspect") or {}).get(day, 0)),
                   sum(1 for c in self.own(domain) if c.kind == "inspect" and c.day == day))
        if mine:
            used[self.repo] = mine
        unknown = tuple(self.unknown(domain, {"inspect"}))
        held = UNKNOWN_HOLDBACK * len(unknown)      # v20 (C29.B): an unreadable spend is never counted as zero
        return Room(max(0, limit - margin - sum(used.values()) - held), dict(used), unknown, held)

    # ---- overlap report ----

    def report(self, domain: str, today: date | None = None, days: int = KEEP_DAYS) -> dict:
        """What this engine and each sibling both did on the site in the last `days` days, for the dashboard. This
        engine's side is every dated action its records hold (not only the newest per address, as in its claims
        file); a URL or post shared with two siblings counts once in the totals."""
        domain, today = _dom(domain), today or self.today
        since = str(today - timedelta(days=days))
        self._own_doc(domain)
        mine = [c for c in self._dated.get(domain, ()) if c.day >= since]
        by_repo = defaultdict(list)
        for c in self.siblings(domain):
            if c.day >= since:
                by_repo[c.repo].append(c)

        def days_by(cs, kinds, key) -> dict:
            """{address: every day it was acted on}"""
            got = defaultdict(set)
            for c in cs:
                if c.kind in kinds and (c.url or c.post_id):
                    got[key(c)].add(c.day)
            return got

        def near(a: dict, b: dict, k: str, within: int) -> bool:
            return any(abs((date.fromisoformat(x) - date.fromisoformat(y)).days) <= within for x in a[k] for y in b[k])

        def ours_after(a: dict, b: dict, k: str, within: int) -> bool:
            """The closest pair's action of this engine is on or after GATES_SINCE (v18: after v17's gates)."""
            pairs = sorted((abs((date.fromisoformat(x) - date.fromisoformat(y)).days), x) for x in a[k] for y in b[k])
            pairs = [p for p in pairs if p[0] <= within]
            return bool(pairs) and pairs[0][1] >= GATES_SINCE

        def first(a: dict, b: dict, k: str, within: int) -> str:
            """Who acted first on `k` in its closest pair of days within `within` (ours in `a`, the sibling's in
            `b`): "they_duplicated_us" (ours first), "we_duplicated_them", or "same_day"."""
            pairs = sorted((abs((date.fromisoformat(x) - date.fromisoformat(y)).days), x, y) for x in a[k] for y in b[k])
            pairs = [p for p in pairs if p[0] <= within]
            if not pairs:
                return ""
            _, x, y = pairs[0]
            return "same_day" if x == y else ("they_duplicated_us" if x < y else "we_duplicated_them")
        url_key = lambda c: exact_key(c.url) if c.url else ""          # noqa: E731
        post_key = lambda c: norm_url(c.url) if c.url else f"post:{c.post_id}"   # noqa: E731
        sub, ins, edits = days_by(mine, BING_FAMILY, url_key), days_by(mine, ("inspect",), url_key), days_by(mine, ("edit",), post_key)
        names = ("submitted_by_both", "inspected_by_both_7d", "posts_edited_by_both", "posts_edited_by_both_3d")
        union = {k: set() for k in names}
        out = {"window_days": days, **{k: 0 for k in names}, "by_repo": {}}
        direction = {k: {d: 0 for d in DIRECTIONS} for k in ("submitted_by_both", "inspected_by_both_7d", "posts_edited_by_both_3d")}
        after = {k: {d: 0 for d in DIRECTIONS} for k in direction}
        for repo, cs in by_repo.items():
            t_sub, t_ins, t_edit = days_by(cs, BING_FAMILY, url_key), days_by(cs, ("inspect",), url_key), days_by(cs, ("edit",), post_key)
            both = set(t_edit) & set(edits)
            found = {"submitted_by_both": (set(t_sub) & set(sub)) - {""},
                     "inspected_by_both_7d": {k for k in set(t_ins) & set(ins) - {""} if near(ins, t_ins, k, 6)},
                     "posts_edited_by_both": both,
                     "posts_edited_by_both_3d": {k for k in both if near(edits, t_edit, k, 3)}}
            out["by_repo"][repo] = {k: len(v) for k, v in found.items()}
            # direction (v17, C26.G): which engine acted first on each shared address, from the dated actions
            mine_t = {"submitted_by_both": (sub, t_sub, KEEP_DAYS), "inspected_by_both_7d": (ins, t_ins, 6),
                      "posts_edited_by_both_3d": (edits, t_edit, 3)}
            dirs = {}
            for k, (a_, b_, w) in mine_t.items():
                cnt = Counter(first(a_, b_, x, w) for x in found[k])
                cnt.pop("", None)
                dirs[k] = {d: cnt.get(d, 0) for d in DIRECTIONS}
                late = Counter(first(a_, b_, x, w) for x in found[k] if ours_after(a_, b_, x, w))
                for d in DIRECTIONS:
                    after[k][d] += late.get(d, 0)
                for d in DIRECTIONS:
                    direction[k][d] += cnt.get(d, 0)
            out["by_repo"][repo]["direction"] = dirs
            for k, v in found.items():
                union[k] |= v
        out.update({k: len(v) for k, v in union.items()})
        out["direction"] = direction
        out["after_gates"] = {"since": GATES_SINCE, **after}   # v18: overlaps where this engine acted after v17's gates
        return {"domain": domain, "day": str(today), "siblings": self.status(domain), "overlaps": out,
                "inspect_today": asdict(self.inspect_room(domain, today)),
                "unknown": {k: self.unknown(domain, {k}) for k in KINDS}}


def _read_seen(domain: str) -> dict:
    """data/coord/seen/<domain>.json: {"<repo> <exact URL>": [fingerprint, since, day], "<repo> #full_batch": day, ...}."""
    doc = store.read_json(seen_path(domain), {})
    out: dict[str, dict] = {}
    for key, v in (doc if isinstance(doc, dict) else {}).items():
        repo, _, k = key.partition(" ")
        if k and (isinstance(v, list) or (k.startswith("#") and isinstance(v, str))):
            out.setdefault(repo, {})[k] = v
    return out


# ---------------- one instance per run, and the helpers the modules call ----------------

_RUN: Coord | None = None
_RUN_LOCK = threading.Lock()


def current(**kw) -> Coord:
    """This run's Coord (created on first use; keyword arguments apply only then)."""
    global _RUN
    with _RUN_LOCK:
        if _RUN is None:
            _RUN = Coord(**kw)
        return _RUN


def active() -> Coord | None:
    """This run's Coord when the cli started one, else None: modules consult the siblings only inside a real run,
    so a module called on its own (tests, scripts) neither reads the network nor writes claims."""
    return _RUN


def reset(**kw) -> Coord:
    """A new Coord for this process: tests, or a run that must re-read the siblings."""
    global _RUN
    with _RUN_LOCK:
        _RUN = Coord(**kw)
        return _RUN


def _saving(domain: str) -> set[str]:
    """Post ids and URLs of this site's writes left in "saving" (a run stopped mid-save): their leases stay."""
    out: set[str] = set()
    for name in ("fixes", "prune", "consolidate"):
        rows = store.read_json(store.data(name, f"{domain}.json"), []) or []
        for r in rows if isinstance(rows, list) else []:
            if isinstance(r, dict) and r.get("result") == "saving":
                out |= {str(r.get("post_id") or ""), str(r.get("url") or "")} - {""}
    return out


def end_run() -> int:
    """At the end of a run (cli.entry, success or not): drop every lease this run took except those of a write left
    in "saving", so no leftover lease is published and holds a sibling for hours. Returns how many were dropped."""
    co = _RUN
    if co is None:
        return 0
    dropped = 0
    with co._lock:
        for domain, doc in list(co._own.items()):
            leases = doc.get("leases") or []
            if not leases:
                continue
            keep = _saving(domain)
            doc["leases"] = [l for l in leases if str(l.get("post_id") or "") in keep or str(l.get("url") or "") in keep]
            dropped += len(leases) - len(doc["leases"])
            co._write_own(domain, doc, co.today)
    return dropped


def should_submit(domain: str, url: str, kind: str = "bing", days: int = 30, changed=None, today=None,
                  include_self: bool = True) -> Decision:
    return current().should_submit(domain, url, kind, days, changed, today, include_self)


def should_inspect(domain: str, url: str, days: int = 7, changed=None, today=None, include_self: bool = True) -> Decision:
    return current().should_inspect(domain, url, days, changed, today, include_self)


def post_recently_edited(domain: str, url_or_post_id, days: int = 3, today=None, include_self: bool = False) -> Decision:
    return current().post_recently_edited(domain, url_or_post_id, days, today, include_self)


def inspect_room(domain: str, today=None) -> Room:
    return current().inspect_room(domain, today)


def record(domain: str, kind: str, items, day=None) -> int:
    return current().record(domain, kind, items, day)


def run(ctx, site) -> dict:
    """The daily step (cli PER_SITE "coord"): rewrite this engine's claims file for the siblings, and write
    data/coord/report/<domain>.json (sibling status, overlaps, URL Inspection room) for the dashboard."""
    c = current(today=ctx.day, log=ctx.log, repo=getattr(ctx.cfg, "repository", "") or THIS_REPO)
    doc = c.sync(site.domain, ctx.day)
    rep = c.report(site.domain, ctx.day)
    store.write_json(store.data("coord", "report", f"{site.domain}.json"), rep)
    o = rep["overlaps"]
    unknown = sorted({_short(r) for rs in rep["unknown"].values() for r in rs})
    store.log_run("coord", site.domain, f"{len(doc['claims'])} own claims; last {o['window_days']} days, with siblings: "
                  f"{o['submitted_by_both']} URLs sent to Bing by both, {o['inspected_by_both_7d']} inspected within 7 days "
                  f"of each other ({o['direction']['inspected_by_both_7d']['we_duplicated_them']} after a sibling), "
                  f"{o['posts_edited_by_both_3d']} posts saved within 3 days of each other "
                  f"({o['direction']['posts_edited_by_both_3d']['we_duplicated_them']} after a sibling)"
                  + (f"; unknown: {', '.join(unknown)}" if unknown else ""), ctx.day)
    # an engine that does what this one does but publishes nothing readable: what would be read if it published (v18)
    would = {r: f"{r} {SOURCES.get(r, ((('data/coord/{d}.json', 'coord'),)))[-1][0].format(d=site.domain)} (schema {SCHEMA})"
             for rs in rep["unknown"].values() for r in rs}
    return {"claims": len(doc["claims"]), "overlaps": {k: v for k, v in o.items() if k != "by_repo"},
            "inspect_left_today": rep["inspect_today"]["left"], "unknown": unknown,
            **({"would_read": dict(sorted(would.items()))} if would else {}),
            "leases": len(doc.get("leases") or [])}
