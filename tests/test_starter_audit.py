"""Mutate valid generated graphs without changing their decision records."""

import pytest
from test_direct_start import ready

from panodraw_mcp.engineering import check
from panodraw_mcp.project_codec import ProjectV2
from panodraw_mcp.starter_audit import audit_starters

A, B = "dol-cell-b1-", "dol-cell-b2-"


@pytest.fixture
def group(tmp_path):
    _, p, _ = ready(tmp_path)
    assert not audit_starters(p)
    return p.model_dump()


def test_missing_holding(group):
    p = ProjectV2.model_validate(group)
    p.coupling.holding.pop()
    assert any(
        s.startswith("DIRECT_START_MISMATCH holding/") for s in audit_starters(p)
    )
    group["coupling"]["holding"].pop()
    with pytest.raises(ValueError, match="DIRECT_START_HOLDING_REQUIRED"):
        ProjectV2.model_validate(group)


def _audit(data):
    p = ProjectV2.model_validate(data)
    rules = check(p, "connectivity")["rules"]
    # None of these faults can be diagnosed by a single isolated holding test.
    assert [r["status"] for r in rules if r["code"] == "HOLDING_LOGIC"] == [
        "PASS",
        "PASS",
    ]
    audit = next(r for r in rules if r["code"] == "DIRECT_START_CIRCUITS")
    assert audit["status"] == ("FAIL" if audit["violations"] else "PASS")
    return audit["violations"]


def test_foreign_contact_parallel_to_start(group):
    op = next(
        m for m in group["coupling"]["mechanisms"] if m["device"] == B + "contactor"
    )
    op["auxiliary"].append("extra")
    group["device_paths"].append(
        dict(id="extra", a="in", b="out", kind="normally_open", source=op["source"])
    )
    for port, side, net in (("in", "a", "enabled"), ("out", "b", "run")):
        group["ports"].append(
            dict(
                id=port,
                device=op["device"],
                label=port,
                role="positive",
                source=op["source"],
            )
        )
        group["wires"].append(
            dict(
                id=port,
                a=A + "start-no-" + side,
                b=port,
                function=A + "control",
                net=A + net,
                source=op["source"],
            )
        )
    assert any(s.startswith("DIRECT_START_BYPASS") for s in _audit(group))
    group["wires"].pop()  # A one-sided auxiliary tap does not bridge the start.
    assert not _audit(group)


def test_trip_wires_and_tests_swapped_together(group):
    a, b = group["coupling"]["holding"]
    x, y = a["trip"], b["trip"]
    a["trip"], b["trip"] = y, x
    for w in group["wires"]:
        for side in ("a", "b"):
            path, suffix = w[side].rsplit("-", 1)
            if path in (x, y):
                w[side] = (x if path == y else y) + "-" + suffix
    issues = _audit(group)
    assert any(s.startswith("DIRECT_START_MISMATCH holding/") for s in issues)
    assert "DIRECT_START_OPEN " + A + "trip" in issues


def test_contactor_fed_from_protection_input(group):
    wires = {w["id"]: w for w in group["wires"]}
    feed = wires[A + "feed-L1"]
    wires[A + "protected-L1"].update(a=feed["b"], net=feed["net"])
    assert "DIRECT_START_OPEN " + A + "protected-L1" in _audit(group)
    group["direct_starts"] = []
    assert not audit_starters(ProjectV2.model_validate(group))


def test_terminal_shunted(group):
    wires = {w["id"]: w for w in group["wires"]}
    panel = wires[A + "panel-1"]
    group["wires"].append(dict(panel, id="around", b=wires[A + "field-1"]["b"]))
    assert any(s.startswith("DIRECT_START_BYPASS") for s in _audit(group))


def test_print_labels_and_wire_direction_do_not_define_the_graph(group):
    group["devices"][0]["tag"] = "Power"
    for i, w in enumerate(group["wires"], 1):
        w.update(a=w["b"], b=w["a"], number=str(1000 + i))
    assert not _audit(group)
