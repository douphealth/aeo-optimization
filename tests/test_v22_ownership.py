"""v22 (C32.B): one authoritative writer per URL and scope. Every WordPress write kind the engine has is in
contracts/ownership.yaml `writes`, its scope has exactly one owning engine, and a kind another engine owns is an
open, listed conflict (the owner decides), never silent."""
from aeo import ownership


def test_every_engine_write_kind_has_an_owner_entry():
    missing = [k for k in ownership.write_kinds() if not ownership.writer_of(k)[0]]
    assert not missing, f"write kinds with no entry in contracts/ownership.yaml writes: {missing}"


def test_each_scope_has_exactly_one_owner():
    unowned = {k: ownership.writer_of(k) for k in ownership.write_kinds() if not ownership.writer_of(k)[1]}
    assert not unowned, f"scopes owned by no engine or by several: {unowned}"


def test_kinds_another_engine_owns_are_listed_conflicts():
    foreign = {k for k in ownership.write_kinds() if ownership.writer_of(k)[1] != "aeo"}
    listed = set(ownership.siblings()["conflicts"])
    assert foreign == listed, f"undeclared: {foreign - listed}; stale: {listed - foreign}"


def test_growthpilot_is_recorded_as_publishing_nothing():
    gp = ownership.siblings()["publishes_nothing"]["growthpilot"]
    assert gp["repo"] == "douphealth/growthpilot-ai" and gp["publishes"] == "nothing"
