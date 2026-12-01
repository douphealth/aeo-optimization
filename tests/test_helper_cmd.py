"""`aeo helper`: installs the WordPress helper through infra/install_helper.py with the saved logins. No network."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from aeo import cli, notify, store

ROOT = Path(__file__).resolve().parents[1]
YAML = """timezone: Europe/Athens
owner: owner
auto_fix: []
submit_to_index: false
sites:
  - {domain: a.com, name: A}
  - {domain: b.com, name: B}
  - {domain: c.com, name: C, wordpress: false}
"""


@pytest.fixture
def calls(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "ROOT", tmp_path)
    monkeypatch.setitem(notify.DISABLED, "value", notify.DISABLED.get("value", False))
    (tmp_path / "sites.yaml").write_text(YAML, encoding="utf-8")
    sys.path.insert(0, str(ROOT / "infra"))
    import install_helper
    seen = []
    monkeypatch.setattr(install_helper, "main", lambda argv: seen.append(list(argv)) or 0)
    return tmp_path, seen


def test_helper_installs_on_every_wordpress_site(calls):
    _, seen = calls
    assert cli.main(["helper", "--no-post"]) == 0
    assert seen == [["--site", "a.com", "--site", "b.com"]]          # c.com is not WordPress


def test_helper_without_fixes_only_looks(calls):
    _, seen = calls
    assert cli.main(["helper", "--site", "b.com", "--no-fix", "--no-post"]) == 0
    assert seen == [["--site", "b.com", "--dry-run"]]


def test_helper_never_touches_a_paused_site(calls):
    home, seen = calls
    (home / "control").mkdir()
    (home / "control" / "settings.json").write_text(json.dumps({"paused": ["a.com"]}), encoding="utf-8")
    assert cli.main(["helper", "--no-post"]) == 0
    assert seen == [["--site", "b.com"]]
    assert cli.main(["helper", "--site", "a.com", "--no-post"]) == 1     # named, still paused
    assert len(seen) == 1


def test_helper_is_never_scheduled():
    from aeo.config import load
    cfg = load(ROOT / "sites.yaml")
    days = [__import__("datetime").date(2026, 12, d) for d in range(1, 15)]
    for day in days:
        for slot in ("morning", "afternoon"):
            assert "helper" not in cli.due(day, slot, cfg)


def test_helper_inspect_only_reads(calls):
    _, seen = calls
    assert cli.main(["helper", "inspect", "--no-post"]) == 0
    assert seen == [["--site", "a.com", "--site", "b.com", "--inspect"]]
