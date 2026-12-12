"""v21 (C30.E): the secret scanner, the backup retention plan and the private-storage migration plan (all read-only)."""
import subprocess
from datetime import date
from pathlib import Path

from aeo import privacy

ROOT = Path(__file__).resolve().parents[1]
FAKE_GH = "ghp_" + "A1b2C3d4" * 5            # built at run time: the scanner never meets it in this file
FAKE_PW = "bob:" + " ".join(["Ab3d", "Ef4h", "Ij5l", "Mn6p", "Qr7t", "Uv8x"])


def test_real_credential_shapes_are_found_and_masked():
    text = "\n".join([
        f'token = "{FAKE_GH}"',
        f'WP_AUTH_GEARUPTOFIT_COM="{FAKE_PW}"',
        '{"private_key": "-----BEGIN PRIVATE KEY-----\\n' + "M" * 400 + '\\n-----END PRIVATE KEY-----\\n"}',
        "key: AIza" + ("x1Y2z3" * 6)[:35],
        "https://user:" + "hunter22" + "secret@db.internal.net/x",
    ])
    found = privacy.scan_text(text, "f")
    assert [f["line"] for f in found] == [1, 2, 3, 4, 5]
    assert all(FAKE_GH not in f["text"] and "M" * 50 not in f["text"] for f in found)


def test_secret_names_and_documented_placeholders_are_not_findings():
    text = "\n".join([
        '"secret": "WP_AUTH_AFFILIATEMARKETINGFORSUCCESS_COM",',
        "BING_API_KEY: ${{ secrets.BING_API_KEY }}",
        'e.g. WP_AUTH_X="user:abcd efgh ijkl mnop qrst uvwx"',
        '"private_key": "-----BEGIN PRIVATE KEY-----\\nabc\\n-----END PRIVATE KEY-----\\n"',
        f'token = "{FAKE_GH}"  # secret-scan: allow',
    ])
    assert privacy.scan_text(text, "f") == []


def test_a_listed_fingerprint_of_a_known_fake_is_not_a_finding(tmp_path):
    fake = "https://user:" + "hunter22" + "secret@db.internal.net"
    fp = privacy.fingerprint(fake)
    (tmp_path / privacy.ALLOW_FILE).write_text(f"# known fakes\n{fp}  # a test\n")
    assert privacy.allowed(tmp_path) == {fp}
    assert privacy.scan_text(fake + "/x", "f", privacy.allowed(tmp_path)) == []
    assert privacy.scan_text(fake + "/x", "f")[0]["fingerprint"] == fp


def test_no_tracked_file_holds_a_credential():
    found = privacy.scan_files(privacy.tracked(ROOT), ROOT)
    assert found == [], found[:5]


def test_a_commit_range_is_scanned_line_by_line(tmp_path):
    def git(*a):
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=tmp_path, check=True,
                       capture_output=True)
    git("init", "-q")
    (tmp_path / "a.txt").write_text("hello\n")
    git("add", "."); git("commit", "-qm", "one")
    (tmp_path / "a.txt").write_text(f"hello\ntoken = '{FAKE_GH}'\n")
    git("commit", "-qam", "two")
    (tmp_path / "a.txt").write_text("hello\n")                       # removed again: the tree is clean ...
    git("commit", "-qam", "three")
    assert privacy.scan_files(privacy.tracked(tmp_path), tmp_path) == []
    hits = privacy.scan_range("HEAD~2..HEAD", tmp_path)               # ... but the push still carried it
    assert [h["kind"] for h in hits] == ["GitHub token"] and hits[0]["file"] == "a.txt"


def test_retention_is_a_dry_run_that_keeps_young_newest_and_referenced_backups(tmp_path):
    b = tmp_path / "backups" / "x.com"
    b.mkdir(parents=True)
    for name in ("5-2026-01-01.html", "5-2026-02-01.html", "5-2026-03-01.html", "5-2026-12-01.html",
                 "7-2026-01-01-meta_trim.json", "9-2026-01-01.html", "9-2026-01-05.html"):
        (b / name).write_text("<p>copy</p>")
    (tmp_path / "data" / "fixes").mkdir(parents=True)
    (tmp_path / "data" / "fixes" / "x.com.json").write_text('[{"backup": "backups/x.com/5-2026-02-01.html"}]')
    plan = privacy.retention_plan(tmp_path, days=90, today=date(2026, 12, 12))
    assert sorted(r["file"].rsplit("/", 1)[1] for r in plan["would_prune"]) == ["5-2026-01-01.html", "5-2026-03-01.html",
                                                                                  "9-2026-01-01.html"]
    assert plan["policy"]["dry_run"] is True and len(list(b.iterdir())) == 7, "nothing deleted"
    assert plan["kept"] == {"young": 1, "named by a data/ record": 1, "newest of its post and fix": 2}


def test_the_migration_plan_classifies_every_tracked_data_file_and_moves_nothing():
    plan = privacy.migration_plan(ROOT)
    assert plan["dry_run"] is True
    classes = {c["class"]: c for c in plan["classes"]}
    assert classes["page copies (post HTML backups)"]["private"] is True
    assert plan["private_bytes"] > 0 and plan["public_bytes"] >= 0
    assert sum(c["files"] for c in plan["classes"]) == sum(
        1 for f in privacy.tracked(ROOT) if f.startswith(("data/", "backups/", "control/", "reports/", "master/")))


def test_the_scan_runs_on_every_push_without_an_install():
    wf = (ROOT / ".github" / "workflows" / "secret-scan.yml").read_text(encoding="utf-8")
    assert "python -m aeo.privacy secret-scan --range" in wf and "pip install" not in wf
    assert "on:\n  push:\n" in wf


# ---------------- C31.G: plain text and public addresses are no findings; real values beside them still are ----------------

FB = "https://firebasestorage.googleapis.com/v0/b/x.appspot.com/o/a.webp?alt=media{}token=87a54f44-4e5d-4d1f-8313-575dd20e43be"


def test_public_firebase_images_slugs_and_sentences_are_not_findings():
    for line in [f'<img src="{FB.format("&")}">', f'<img src="{FB.format("&amp;")}">', f'<img src="{FB.format("&#038;")}">',
                 "https://x.com/?token=best-running-shoes-for-flat-feet-2026",
                 "secret: the-best-10-indoor-plants-for-dark-rooms",
                 '"token": "the-complete-guide-to-running-shoes-for-2026"',
                 "Tip:this will make your legs burn", "Note:over 2000 more kids play here",
                 "password: must have more than 2000 keys"]:
        assert privacy.scan_text(line, "f") == [], line


def test_a_real_value_beside_a_public_address_or_in_a_key_shape_is_found():
    uuid = "87a54f44-4e5d-4d1f-8313-" + "575dd20e43be"                 # built at run time
    key = "q7Rk2mZ9xW4" + "vB8nT3pLs6Yd1"
    for line in [f"{FB.format('&')} token={key}", f"https://api.x.com/v1?token={uuid}", f"secret: {uuid}",
                 f"https://evil.example/x?alt=media&token={uuid}", f'"token": "{key}-{key}"', FAKE_PW]:
        assert [f["line"] for f in privacy.scan_text(line, "f")] == [1], line


def test_no_backup_holds_a_credential():
    import gzip
    found = []
    for p in (ROOT / "backups").rglob("*.gz"):
        found += privacy.scan_text(gzip.decompress(p.read_bytes()).decode("utf-8", "replace"), p.name, privacy.allowed(ROOT))
    assert found == [], found[:3]
