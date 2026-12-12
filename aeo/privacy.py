"""Privacy tools (engine v21, docs/engine-contracts.md C30.E): a secret scanner, a backup retention plan and a plan
for moving operational data to private storage. All three only read; none deletes, moves or uploads anything.

- `python -m aeo secret-scan [--range A..B]`: every tracked file (or the lines added in a commit range) against the
  patterns of real credentials. A secret's NAME (`WP_AUTH_GEARUPTOFIT_COM`, `${{ secrets.BING_API_KEY }}`) is never
  a finding: only a value shaped like a key, token, private key or login. Exit 1 on a finding; the line is printed
  with the value masked. A line that must hold such a shape (a test's fake key) carries `secret-scan: allow`.
- `python -m aeo retention [--days 90]`: which files under backups/ a retention policy would remove (dry run, report
  only; the owner deletes by hand). Kept always: every backup younger than `--days`, the newest backup of each
  post and fix kind, and any backup whose file name a data/ record names (an undo still needs it).
- `python -m aeo privacy-plan`: what the public repository holds under data/ and backups/, by class, in bytes, and
  the steps to move the private classes to private storage. A plan only: nothing is migrated.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOW = "secret-scan: allow"
ALLOW_FILE = ".secret-scan-allow"      # fingerprints of known fakes already in history (a test's stub), one per line
MAX_BYTES = 5_000_000
LONG_LINE, WINDOW = 20_000, 400

# (name, pattern): shapes of real credentials, never of their names
PATTERNS: list[tuple[str, re.Pattern]] = [
    ("private key", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----")),
    ("Google service-account key", re.compile(r'"private_key"\s*:\s*"-----BEGIN')),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})\b")),
    ("AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("Slack token", re.compile(r"\bxox[abprs]-[0-9A-Za-z-]{10,}\b")),
    ("Stripe secret key", re.compile(r"\b(?:sk|rk)_live_[0-9A-Za-z]{16,}\b")),
    ("Anthropic key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}\b")),
    ("OpenAI key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{32,}\b")),
    ("Cloudflare/Bearer token in a header", re.compile(r"(?i)\bauthorization\s*[:=]\s*[\"']?bearer\s+[A-Za-z0-9._\-]{24,}")),
    ("login in a URL", re.compile(r"https?://[^\s/:@\"']+:[^\s/@\"']{6,}@[^\s/\"']+")),
    # a WordPress application password ("user:abcd efgh ijkl mnop qrst uvwx") as WP_AUTH_* holds it
    ("WordPress application password", re.compile(r":(?:[A-Za-z0-9]{4} ){5}[A-Za-z0-9]{4}\b")),
    # v21 review: after a password or WP_AUTH name, with or without the spaces (WordPress accepts both), with or
    # without "user:" before it
    ("WordPress application password after its name", re.compile(
        r"(?i)(?<![A-Za-z0-9])(?:password|passwd|pwd|app[_-]?pass[A-Za-z_]*|wp_auth[A-Za-z0-9_]*)[\"']?\s*[:=]\s*[\"']?"
        r"(?:[^\s:\"']{1,60}:)?((?:[A-Za-z0-9]{4} ?){5}[A-Za-z0-9]{4})(?![A-Za-z0-9])")),
    # v21 review: (?<![A-Za-z0-9]) instead of \b, so env-style names (BING_API_KEY=, AEO_LOCKS_TOKEN:, client_secret)
    # count; a quoted value of 32+ characters
    ("assigned secret value", re.compile(
        r"(?i)(?<![A-Za-z0-9])(?:api[_-]?key|secret|token|password|passwd)(?:[_-][A-Za-z0-9]+)?[\"']?\s*[:=]\s*[\"']"
        r"([A-Za-z0-9_\-+/=]{32,})[\"']")),
    # an unquoted value (a query string, YAML, .env) of 24+ characters with letters and digits (_high_entropy)
    ("unquoted secret value", re.compile(
        r"(?i)(?<![A-Za-z0-9])(?:api[_-]?key|apikey|secret|token|password|passwd)(?:[_-][A-Za-z0-9]+)?\s*[:=]\s*"
        r"([A-Za-z0-9_\-+/]{24,}=*)(?![A-Za-z0-9_\-+/=])")),
]
# a pattern runs only on text holding one of its literal parts (lower case): the scan stays fast on 50 MB of data
NEEDLES = {"private key": ("private key",), "Google service-account key": ("private_key",), "Google API key": ("aiza",),
           "GitHub token": ("ghp_", "gho_", "ghu_", "ghs_", "ghr_", "github_pat_"), "AWS access key": ("akia", "asia"),
           "Slack token": ("xox",), "Stripe secret key": ("_live_",), "Anthropic key": ("sk-ant-",), "OpenAI key": ("sk-",),
           "Cloudflare/Bearer token in a header": ("bearer",), "login in a URL": ("@",),
           "assigned secret value": ("key", "secret", "token", "passw"),
           "unquoted secret value": ("key", "secret", "token", "passw"),
           "WordPress application password after its name": ("passw", "pwd", "app_pass", "app-pass", "apppass", "wp_auth")}
SKIP_SUFFIX = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".gz", ".woff", ".woff2"}


def _mask(line: str, m: re.Match) -> str:
    s = m.group(0)
    return (line[:m.start()] + s[:6] + "...").strip()[-160:]   # nothing after the start of the value


PLACEHOLDER = re.compile(r"(?i)abcd|x{4}|example|placeholder|dummy|fake|redacted|\.\.\.")
SECRET_NAME = re.compile(r"^[A-Z][A-Z0-9_]+$")


def _high_entropy(v: str) -> bool:
    """A value that looks generated: letters and digits, 10+ distinct characters, not an identifier in snake_case."""
    core = v.rstrip("=")
    return (len(core) >= 24 and any(c.isdigit() for c in core) and any(c.isalpha() for c in core)
            and len(set(core)) >= 10 and not re.fullmatch(r"[a-z]+(?:_[a-z0-9]+)+", core))


UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)
# a word (one case, or its first letter a capital) or a number of up to 4 digits
WORD = re.compile(r"[a-z]+|[A-Z][a-z]+|[A-Z]+|\d{1,4}")
FIREBASE = re.compile(r"https?://(?:firebasestorage\.googleapis\.com|[\w.-]+\.firebasestorage\.app)/[^\s\"'<>]*$")


def _words_only(v: str, sep: str) -> bool:
    """`v` is plain words: every part a WORD ("best-running-shoes-for-2026"). A generated key mixes letters and digits,
    or cases, within its parts."""
    parts = re.split(sep, v)
    return len(parts) >= 3 and any(p.isalpha() for p in parts) and all(WORD.fullmatch(p) for p in parts)


def _public_image(line: str, m: re.Match) -> bool:
    """The download token of a public Firebase image, part of the address every page shows (?alt=media&token=<uuid>,
    the & perhaps escaped): it opens that one public file only."""
    before = FIREBASE.search(line[:m.start()])
    return bool(UUID.fullmatch(m.group(1)) and before and "alt=media" in before.group(0))


def _placeholder(name: str, line: str, m: re.Match) -> bool:
    """A documented shape, not a value: a secret's NAME, an example password, a test's stub key, words in a slug or a
    sentence, a public image's address."""
    if name in ("assigned secret value", "unquoted secret value") and (
            _words_only(m.group(1), "[-_/+]") or _public_image(line, m)):
        return True
    if name == "WordPress application password" and _words_only(m.group(0)[1:], " "):
        return True      # "note:this will make your legs burn"
    if name == "assigned secret value":
        return bool(SECRET_NAME.match(m.group(1)))
    if name == "unquoted secret value":
        return bool(SECRET_NAME.match(m.group(1))) or not _high_entropy(m.group(1)) or bool(PLACEHOLDER.search(m.group(1)))
    if name == "WordPress application password after its name":
        v = m.group(1)
        return (not any(c.isdigit() for c in v) or not any(c.isalpha() for c in v) or bool(PLACEHOLDER.search(v))
                or _words_only(v, " "))
    if name in ("private key", "Google service-account key"):
        end = line.find("END", m.end())
        return end != -1 and end - m.end() < 100      # a one-line stub; a real key's body is long
    return bool(PLACEHOLDER.search(m.group(0)))


def fingerprint(match: str) -> str:
    return hashlib.sha1(match.encode("utf-8")).hexdigest()[:16]


def allowed(root: Path = ROOT) -> frozenset:
    try:
        lines = (root / ALLOW_FILE).read_text(encoding="utf-8").splitlines()
    except OSError:
        return frozenset()
    return frozenset(l.split("#", 1)[0].strip() for l in lines if l.split("#", 1)[0].strip())


def scan_text(text: str, where: str = "", allow: frozenset = frozenset()) -> list[dict]:
    """Each pattern runs over the whole text (fast); a hit is judged on its own line. `allow`: fingerprints of known
    fakes (ALLOW_FILE), never findings."""
    out, seen, low = [], set(), text.lower()
    for name, pat in PATTERNS:
        if name in NEEDLES and not any(n in low for n in NEEDLES[name]):
            continue
        for m in pat.finditer(text):
            start = text.rfind("\n", 0, m.start()) + 1
            stop = text.find("\n", m.end())
            stop = stop if stop != -1 else len(text)
            n = text.count("\n", 0, m.start()) + 1
            if stop - start > LONG_LINE:              # v21 review: a long one-line file is judged in a window, not skipped
                start, stop = max(start, m.start() - WINDOW), min(stop, m.end() + WINDOW)
            line = text[start:stop]
            if n in seen or ALLOW in line:
                continue
            lm = pat.match(line, m.start() - start)      # this hit, not the line's first (which may be a public address)
            if lm is None or _placeholder(name, line, lm) or fingerprint(lm.group(0)) in allow:
                continue
            seen.add(n)
            out.append({"file": where, "line": n, "kind": name, "text": _mask(line, lm), "fingerprint": fingerprint(lm.group(0))})
    return sorted(out, key=lambda f: f["line"])


def _git(*args: str, root: Path = ROOT) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", check=True).stdout


def tracked(root: Path = ROOT) -> list[str]:
    return [p for p in _git("ls-files", "-z", root=root).split("\0") if p]


def scan_files(paths: list[str], root: Path = ROOT) -> list[dict]:
    out, allow = [], allowed(root)
    for rel in paths:
        p = root / rel
        if p.suffix.lower() in SKIP_SUFFIX or not p.is_file() or p.stat().st_size > MAX_BYTES:
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        out += scan_text(text, rel, allow)
    return out


def scan_range(rng: str, root: Path = ROOT) -> list[dict]:
    """The lines added in the commits of `rng` (A..B), file by file. A start commit this clone does not hold (a
    force-push replaced it) scans nothing here: the tracked-files scan covers the tree (v21 review). A "+++ " line
    is a file header only before the first hunk of a file ("@@"); inside a hunk it is an added line ("++ ...")."""
    out, cur, allow, in_hunk = [], "", allowed(root), False
    start = rng.split("..", 1)[0] if ".." in rng else ""
    if start:
        try:
            _git("cat-file", "-e", f"{start}^{{commit}}", root=root)
        except subprocess.CalledProcessError:
            print(f"[secret-scan] {start[:12]} is not in this clone (a force-push?): the tracked-files scan covers the tree",
                  flush=True)
            return []
    for line in _git("log", "-p", "--no-color", "--unified=0", "--format=", rng, root=root).splitlines():
        if line.startswith("diff --git "):
            in_hunk, cur = False, ""
        elif not in_hunk and line.startswith("+++ "):
            cur = line[6:] if line.startswith("+++ b/") else ""
        elif line.startswith("@@"):
            in_hunk = True
        elif in_hunk and line.startswith("+") and cur and Path(cur).suffix.lower() not in SKIP_SUFFIX:
            out += [dict(f, file=cur, line=0) for f in scan_text(line[1:], cur, allow)]
    return out


# ---------------------------------------------------------------- backups retention (dry run)

# <post>-<day>[-<fix[+fix…]>].<ext>: a fix name may hold "-" or "+"; ext html, json, html.gz (v21 review)
_BACKUP = re.compile(r"^(?P<post>[^-]+)-(?P<day>\d{4}-\d{2}-\d{2})(?:-(?P<fix>[^.]+))?\.(?P<ext>\w+(?:\.gz)?)$")


def _base(name: str) -> str:
    """A backup's name without ".gz": a record may name either form of the same backup (fixer.load_backup reads both)."""
    return name[:-3] if name.endswith(".gz") else name


def _referenced(root: Path) -> set[str]:
    """Backup file names any data/ record names (an undo command still needs the file)."""
    names, data = set(), root / "data"
    pat = re.compile(r"[\w.-]+-\d{4}-\d{2}-\d{2}(?:-[\w+-]+)?\.(?:html|json)(?:\.gz)?")
    for p in data.rglob("*.json*") if data.exists() else []:
        try:
            if p.stat().st_size <= MAX_BYTES * 4:
                names.update(_base(n) for n in pat.findall(p.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            continue
    return names


def retention_plan(root: Path = ROOT, days: int = 90, today: date | None = None) -> dict:
    today = today or date.today()
    cutoff = (today - timedelta(days=days)).isoformat()
    refs = _referenced(root)
    files = sorted((root / "backups").glob("*/*")) if (root / "backups").exists() else []
    newest: dict[tuple, str] = {}
    parsed = []
    for p in files:
        m = _BACKUP.match(p.name)
        if not p.is_file() or not m:
            continue
        key = (p.parent.name, m["post"], m["fix"] or "")
        newest[key] = max(newest.get(key, ""), m["day"])
        parsed.append((p, m, key))
    prune, kept = [], defaultdict(int)
    for p, m, key in parsed:
        why = ("young" if m["day"] >= cutoff else "newest of its post and fix" if m["day"] == newest[key]
               else "named by a data/ record" if _base(p.name) in refs else "")
        if why:
            kept[why] += 1
        else:
            prune.append({"file": p.relative_to(root).as_posix(), "day": m["day"], "bytes": p.stat().st_size})
    unparsed = [p.relative_to(root).as_posix() for p in files if p.is_file() and not _BACKUP.match(p.name)]
    return {"policy": {"days": days, "cutoff": cutoff, "dry_run": True}, "files": len(parsed) + len(unparsed),
            "bytes": sum(p.stat().st_size for p in files if p.is_file()),
            "would_prune": prune, "would_prune_bytes": sum(r["bytes"] for r in prune), "kept": dict(kept),
            "kept_unparsed": unparsed}


# ---------------------------------------------------------------- private-storage migration (plan only)

CLASSES = [
    # (class, private?, path prefixes) - first match wins
    ("page copies (post HTML backups)", True, ("backups/",)),
    ("write journal and write records", True, ("data/journal/", "data/fixes/", "data/prune/", "data/consolidate/",
                                               "data/refresh/", "data/prepared/", "data/helper/", "data/seo_meta/")),
    ("search, analytics and revenue data", True, ("data/search/", "data/revenue/", "data/indexation/", "data/impact/",
                                                  "data/bing/", "data/answers/", "data/geo/")),
    ("page audits, crawl and triage records", True, ("data/audit/", "data/crawl/", "data/triage/", "data/coord/",
                                                     "data/quality/", "data/sections/", "data/tier_a/")),
    ("owner decisions and control", True, ("control/", "data/control/")),
    ("run records and reports", False, ("data/runs/", "reports/", "master/")),
]


def migration_plan(root: Path = ROOT) -> dict:
    by: dict[str, dict] = {}
    for rel in tracked(root):
        if not rel.startswith(("data/", "backups/", "control/", "reports/", "master/")):
            continue
        cls, private = "other operational data", True
        for name, priv, prefixes in CLASSES:
            if rel.startswith(prefixes):
                cls, private = name, priv
                break
        p = root / rel
        b = by.setdefault(cls, {"class": cls, "private": private, "files": 0, "bytes": 0})
        b["files"] += 1
        b["bytes"] += p.stat().st_size if p.is_file() else 0
    classes = sorted(by.values(), key=lambda r: -r["bytes"])
    return {"dry_run": True, "classes": classes,
            "private_bytes": sum(c["bytes"] for c in classes if c["private"]),
            "public_bytes": sum(c["bytes"] for c in classes if not c["private"]),
            "steps": [
                "1. Owner decision: a private repository (or private storage) for the classes marked private.",
                "2. The workflow checks it out beside this one and sets AEO_HOME to it; the engine reads and writes "
                "data/ and backups/ there (store.ROOT follows AEO_HOME).",
                "3. Copy the private classes over and verify a morning run against the copy (scratch AEO_HOME).",
                "4. Remove them from this repository's tree; history keeps them until the owner rewrites it "
                "(not done by the engine).",
            ]}


def _fmt_kb(n: int) -> str:
    return f"{n / 1_000_000:.1f} MB"


def main(argv: list[str]) -> int:
    cmd, rest = argv[0], argv[1:]
    if cmd == "secret-scan":
        rng = rest[rest.index("--range") + 1] if "--range" in rest else ""
        found = scan_range(rng) if rng else scan_files(tracked())
        for f in found:
            print(f"{f['file']}:{f['line']}: {f['kind']}: {f['text']} (fingerprint {f['fingerprint']})")
        print(f"secret-scan: {len(found)} finding(s) in {'range ' + rng if rng else 'tracked files'}")
        return 1 if found else 0
    if cmd == "retention":
        days = int(rest[rest.index("--days") + 1]) if "--days" in rest else 90
        plan = retention_plan(days=days)
        print(json.dumps(plan, indent=1) if "--json" in rest else
              f"backups/: {plan['files']} files, {_fmt_kb(plan['bytes'])}; older than {days} days and not needed: "
              f"{len(plan['would_prune'])} files, {_fmt_kb(plan['would_prune_bytes'])} (dry run, nothing deleted); "
              f"kept: {plan['kept']}")
        return 0
    if cmd == "privacy-plan":
        plan = migration_plan()
        if "--json" in rest:
            print(json.dumps(plan, indent=1))
            return 0
        for c in plan["classes"]:
            print(f"{'private' if c['private'] else 'public '}  {_fmt_kb(c['bytes']):>9}  {c['files']:>5} files  {c['class']}")
        print(f"to move: {_fmt_kb(plan['private_bytes'])}; stays: {_fmt_kb(plan['public_bytes'])} (plan only, nothing moved)")
        print("\n".join(plan["steps"]))
        return 0
    print(f"unknown command {cmd}", file=sys.stderr)
    return 2


if __name__ == "__main__":   # python -m aeo.privacy secret-scan (standard library only: no install needed)
    sys.exit(main(sys.argv[1:]))
