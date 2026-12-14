"""v23 review: every `concurrency` block in the workflows uses only keys GitHub documents (docs.github.com, Workflow
syntax, `concurrency` and `jobs.<job_id>.concurrency`, read 2026-12-14: `group`, `cancel-in-progress`, and the optional
`queue` with `single` (default) or `max`; `queue: max` with `cancel-in-progress: true` is a validation error). An
unknown key fails the workflow file, which would stop every autopilot run."""
from pathlib import Path

import yaml

WORKFLOWS = sorted((Path(__file__).resolve().parents[1] / ".github" / "workflows").glob("*.yml"))
DOCUMENTED = {"group", "cancel-in-progress", "queue"}


def _blocks():
    for p in WORKFLOWS:
        doc = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        yield p.name, "workflow", doc.get("concurrency")
        for name, job in (doc.get("jobs") or {}).items():
            yield p.name, name, (job or {}).get("concurrency")


def test_concurrency_keys_are_documented_ones():
    seen = 0
    for wf, where, c in _blocks():
        if c is None or isinstance(c, str):        # a bare string is the group name: documented
            continue
        seen += 1
        assert isinstance(c, dict) and "group" in c, (wf, where, c)
        assert set(c) <= DOCUMENTED, (wf, where, sorted(set(c) - DOCUMENTED))
        if "queue" in c:
            assert c["queue"] in ("single", "max"), (wf, where, c)
            assert not (c["queue"] == "max" and c.get("cancel-in-progress") is True), (wf, where, c)
    assert seen >= 3


def test_autopilot_run_job_queues_owner_commands():
    doc = yaml.safe_load((WORKFLOWS[0].parent / "aeo-autopilot.yml").read_text(encoding="utf-8"))
    assert doc["jobs"]["run"]["concurrency"] == {"group": "aeo-engine", "queue": "max", "cancel-in-progress": False}
