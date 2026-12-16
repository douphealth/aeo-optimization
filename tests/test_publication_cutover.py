import pytest

from aeo import prepared, publication, store
from test_v23_review import CTX, CFG, RAW, NEW, S, LiveWP, _approve, _env, _pages

MARKER = "offline-private-backup-marker-2287"


def _runtime(tmp_path, monkeypatch):
    root = tmp_path / "source"
    root.mkdir()
    (root / "sites.yaml").write_text(
        "repository: douphealth/aeo-optimization\nsites:\n  - domain: example.com\n    name: Example\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(store, "ROOT", root)
    return root


def test_approved_edit_readback_and_restore_survive_private_cutover(tmp_path, monkeypatch):
    src = _runtime(tmp_path, monkeypatch)
    fake = LiveWP()
    before = RAW + f"<p>{MARKER}</p>"
    fake.post["raw"] = before
    _env(monkeypatch, src, fake)
    _pages(monkeypatch, fake)
    pid = _approve()
    approved = prepared.apply(CTX, CFG, pid, str(CTX.day))
    assert approved["status"] == "verified", approved
    assert fake.post["raw"] == NEW + f"<p>{MARKER}</p>"
    assert len(fake.saves) == 1

    bundle = tmp_path / "bundle"
    release = publication.stage(src, bundle)
    assert publication.verify_public(bundle) == release
    assert {p.name for p in (bundle / "public").iterdir()} == set(publication.STATIC) | {"data.json"}
    summary = publication._json(bundle / "public" / "data.json")
    assert set(summary) == {"public_summary", "generated", "today", "sites", "open_actions", "detail",
                            "publication_release", "note"}
    assert summary["public_summary"] and summary["sites"] == 1
    assert all(MARKER.encode() not in p.read_bytes() for p in (bundle / "public").iterdir())
    private = bundle / "private"
    assert MARKER.encode() in (private / "runtime" / "backups" / S.domain / (pid + ".json")).read_bytes()
    assert (private / "dashboard" / "operations.json").is_file()
    assert not (bundle / "public" / "private").exists()

    # An approval receipt and its rollback copy must survive recovery into another isolated runtime.
    restored = publication.restore(private, tmp_path / "restored", release)
    monkeypatch.setattr(store, "ROOT", restored)
    assert prepared.apply(CTX, CFG, pid, str(CTX.day))["status"] == "verified"
    assert len(fake.saves) == 1, "an older approval is not replayed after recovery"
    reverted = prepared.apply(CTX, CFG, pid, str(CTX.day), "revert")
    assert reverted["status"] == "rolled_back", reverted
    assert fake.saves == [(NEW + f"<p>{MARKER}</p>", False), (before, True)]


def test_stage_restore_and_publish_verifier_fail_closed(tmp_path, monkeypatch):
    src = _runtime(tmp_path, monkeypatch)
    store.write_json(store.path("backups", S.domain, "synthetic.json"), {"body": MARKER})
    (tmp_path / "repo").mkdir()
    (tmp_path / "repo" / ".git").mkdir()
    with pytest.raises(publication.PublicationError, match="outside every Git worktree"):
        publication.stage(src, tmp_path / "repo" / "bundle")
    bundle = tmp_path / "standalone"
    release = publication.stage(src, bundle)
    with pytest.raises(publication.PublicationError, match="requested release"):
        publication.restore(bundle / "private", tmp_path / "wrong-release", "0" * 32)

    private_item = bundle / "private" / "runtime" / "backups" / S.domain / "synthetic.json"
    private_item.write_text("changed", encoding="utf-8")
    with pytest.raises(publication.PublicationError, match="missing, changed"):
        publication.restore(bundle / "private", tmp_path / "tampered", release)
    assert not (tmp_path / "tampered").exists()

    (bundle / "public" / "raw-report.json").write_text(MARKER, encoding="utf-8")
    with pytest.raises(publication.PublicationError, match="public"):
        publication.verify_public(bundle)