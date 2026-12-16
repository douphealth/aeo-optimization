"""Offline AEO cutover package: public summary, private R2 detail and recoverable runtime.

This command never uploads, deploys, stages Git, or mutates the source runtime. Quiesce the
source before copying. The private destination and its object store must be access-restricted.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import stat
from datetime import date, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

SCHEMA = "aeo-private-publication/1"
STATE_ROOTS = ("data", "backups", "control", "reports", "master", "generated")
STATIC = ("index.html", "app.css", "app.js", "growth.css", "growth.js", "_headers", "robots.txt")
DETAIL = ("data.json", "pages.json", "index.json", "more.json", "operations.json", "growth-batch.json")
SITE_DATA = re.compile(r"(?:sites/|growth-)[a-z0-9][a-z0-9.-]*\.[a-z]{2,}\.json")
RELEASE = re.compile(r"[a-f0-9]{32}")
CHUNK = 1024 * 1024


class PublicationError(ValueError):
    """The staged package is not safe to activate."""


def _ordinary(path: Path):
    st = path.lstat()
    if path.is_symlink() or bool(getattr(st, "st_file_attributes", 0) & 0x400):
        raise PublicationError("Symbolic links and junctions are not allowed in a publication package")
    if not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode)):
        raise PublicationError("Only ordinary files and directories may be staged")
    return st


def _path_kind(path: Path) -> bool:
    return stat.S_ISDIR(_ordinary(path).st_mode)


def _outside_git(target: Path) -> Path:
    target = target.absolute()
    parent = target.parent.resolve(strict=True)
    if parent != target.parent:
        raise PublicationError("The destination must not be reached through a symbolic link")
    if target.exists() or target.is_symlink() or any((p / ".git").exists() for p in (parent, *parent.parents)):
        raise PublicationError("Use a new private destination outside every Git worktree")
    return target


def _json(path: Path):
    _ordinary(path)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise PublicationError("Could not read the publication manifest or dashboard summary") from exc


def _write_json(path: Path, obj) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        f.write("\n")


def _runtime_files(root: Path) -> dict[str, Path]:
    files = {}

    def visit(path: Path):
        if _path_kind(path):
            for entry in sorted(path.iterdir()):
                visit(entry)
        else:
            files[path.relative_to(root).as_posix()] = path

    for name in (*STATE_ROOTS, "sites.yaml"):
        path = root / name
        if path.exists() or path.is_symlink():
            visit(path)
    if "sites.yaml" not in files:
        raise PublicationError("The runtime snapshot must contain sites.yaml")
    return files


def _stamp(path: Path):
    st = _ordinary(path)
    return st.st_ino, st.st_size, st.st_mtime_ns


def _digest(path: Path, output: Path | None = None) -> dict:
    before = _stamp(path)
    h = hashlib.sha256()
    n = 0

    def chunks(inp, out=None):
        nonlocal n
        while block := inp.read(CHUNK):
            h.update(block)
            n += len(block)
            if out is not None:
                out.write(block)

    with path.open("rb") as f:
        if output is None:
            chunks(f)
        else:
            output.parent.mkdir(exist_ok=True, parents=True)
            with output.open("xb") as dst:
                chunks(f, dst)
    if _stamp(path) != before or n != before[1]:
        raise PublicationError("A source file changed while it was being staged")
    return {"size": n, "sha256": h.hexdigest()}


def _copy_runtime(source: Path, destination: Path) -> dict:
    files = _runtime_files(source)
    stamps = {name: _stamp(path) for name, path in files.items()}
    manifest = {name: _digest(path, destination / name) for name, path in files.items()}
    after = {name: _stamp(path) for name, path in _runtime_files(source).items()}
    if stamps != after:
        raise PublicationError("The runtime changed during the copy; pause the writer and retry")
    return manifest


def _summary(raw: dict, release: str) -> dict:
    def count(k: str) -> int:
        v = raw.get(k)
        if type(v) is not int or v < 0:
            raise PublicationError("An aggregate count in the staged dashboard is invalid")
        return v

    try:
        generated = datetime.fromisoformat(raw["generated"])
        today = date.fromisoformat(raw["today"])
    except (TypeError, ValueError, KeyError) as exc:
        raise PublicationError("The staged dashboard did not supply valid dates") from exc
    return {"public_summary": True, "generated": generated.isoformat(), "today": today.isoformat(),
            "sites": count("sites"), "open_actions": count("open_actions"),
            "detail": "api/detail?file=data.json", "publication_release": release,
            "note": "Summary only. Detailed evidence requires the owner Access login."}


def _dashboard_files(private_assets: Path) -> dict[str, Path]:
    files = {}
    for name in DETAIL:
        path = private_assets / name
        if not path.is_file():
            raise PublicationError("The private dashboard package is incomplete")
        files[name] = path
    for p in private_assets.glob("growth-*.json"):
        if SITE_DATA.fullmatch(p.name):
            files[p.name] = p
    if (private_assets / "sites").exists():
        _ordinary(private_assets / "sites")
        for p in (private_assets / "sites").iterdir():
            key = p.relative_to(private_assets).as_posix()
            if SITE_DATA.fullmatch(key):
                files[key] = p
    return files


def stage(runtime: Path, destination: Path) -> str:
    """Create public/ and private/ in a new bundle, never in a live Git checkout."""
    from . import site, store

    _ordinary(runtime)
    source = runtime.resolve(strict=True)
    if not source.is_dir():
        raise PublicationError("The runtime path is not a directory")
    out = _outside_git(destination)
    if source == out or source in out.parents:
        raise PublicationError("The package destination must not be inside an input runtime")
    release = uuid4().hex
    out.mkdir()
    public, private = out / "public", out / "private"
    public.mkdir()
    private.mkdir()
    snapshot = private / "runtime"
    snapshot.mkdir()
    state = _copy_runtime(source, snapshot)
    previous = store.ROOT
    try:
        store.ROOT = snapshot
        with TemporaryDirectory(prefix="render-", dir=private) as work:
            build = Path(work)
            site.build(build, force_private=True)
            for name in STATIC:
                _ordinary(build / name)
                shutil.copyfile(build / name, public / name)
            raw = _json(build / "data.json")
            if not isinstance(raw, dict) or raw.get("public_summary") is not True:
                raise PublicationError("The dashboard did not render a public summary")
            _write_json(public / "data.json", _summary(raw, release))
            detail = {name: _digest(path, private / "dashboard" / name)
                      for name, path in _dashboard_files(build / site.PRIVATE_DIR).items()}
    finally:
        store.ROOT = previous
    public_files = {name: _digest(public / name) for name in (*STATIC, "data.json")}
    _write_json(private / "manifest.json", {"schema": SCHEMA, "release": release,
                                          "runtime": state, "dashboard": detail, "public": public_files})
    # A missing marker means staging stopped; never use the public side until the manifest was written last.
    _write_json(out / "READY.json", {"schema": SCHEMA, "release": release})
    return release


def verify_public(bundle: Path) -> str:
    """Check that the only deployable files are the exact allowlisted output bytes."""
    _ordinary(bundle)
    _ordinary(bundle / "private")
    ready = _json(bundle / "READY.json")
    manifest = _json(bundle / "private" / "manifest.json")
    public = bundle / "public"
    _ordinary(public)
    allow = set(STATIC) | {"data.json"}
    if not isinstance(ready, dict) or not isinstance(manifest, dict) or ready.get("schema") != SCHEMA \
            or manifest.get("schema") != SCHEMA or ready.get("release") != manifest.get("release") \
            or not RELEASE.fullmatch(str(ready.get("release") or "")):
        raise PublicationError("The public package is not tied to a completed private release")
    if set(p.name for p in public.iterdir()) != allow:
        raise PublicationError("An unexpected or missing public file prevents publication")
    if {name: _digest(public / name) for name in allow} != manifest.get("public"):
        raise PublicationError("Public artifact hashes no longer match the reviewed release")
    return ready["release"]


def restore(private: Path, destination: Path, release: str) -> Path:
    """Recover verified state into a fresh output; never overwrite a production runtime."""
    out = _outside_git(destination)
    _ordinary(private)
    m = _json(private / "manifest.json")
    if not isinstance(m, dict) or m.get("schema") != SCHEMA or m.get("release") != release \
            or not RELEASE.fullmatch(release) or not isinstance(m.get("runtime"), dict):
        raise PublicationError("The private manifest does not match the requested release")
    source = private / "runtime"
    _ordinary(source)
    if source.resolve() in out.parents:
        raise PublicationError("The restore destination cannot be inside the snapshot")
    files = _runtime_files(source)
    verified = {name: _digest(path) for name, path in files.items()}
    if verified != m["runtime"]:
        raise PublicationError("The private rollback snapshot is missing, changed, or contains extra files")
    out.mkdir()
    if _copy_runtime(source, out) != verified:
        raise PublicationError("Restored data did not match the verified snapshot")
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    create = commands.add_parser("stage")
    create.add_argument("--runtime", required=True, type=Path)
    create.add_argument("--destination", required=True, type=Path)
    check = commands.add_parser("verify-public")
    check.add_argument("--bundle", required=True, type=Path)
    recover = commands.add_parser("restore")
    recover.add_argument("--private", required=True, type=Path)
    recover.add_argument("--destination", required=True, type=Path)
    recover.add_argument("--release", required=True)
    args = parser.parse_args()
    try:
        if args.action == "stage":
            release = stage(args.runtime, args.destination)
            print(f"Staged AEO publication {release}; nothing uploaded or deployed.")
        elif args.action == "verify-public":
            release = verify_public(args.bundle)
            print(f"Public-only artifact verified for {release}; verify private activation before any upload.")
        else:
            restore(args.private, args.destination, args.release)
            print("Verified runtime restored to a new directory; no live state was changed.")
    except (OSError, PublicationError) as exc:
        parser.exit(2, f"Publication held: {exc}\n")


if __name__ == "__main__":
    main()