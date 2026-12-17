"""The same explicit graph exercises tracing, rendering and circuit logic."""

import json
from pathlib import Path

import pytest

from panodraw_mcp.cli import invoke
from panodraw_mcp.service import Panodraw
from panodraw_mcp.store import Workspace, json_bytes


def sample():
    return json.loads(
        (Path(__file__).parents[1] / "examples/direct-start.json").read_text(
            encoding="utf8"
        )
    )


def machine(tmp_path, config):
    svc = Panodraw(Workspace(tmp_path))
    response = invoke(svc, "project", json_bytes(config["create"]))
    project_id = response["id"]
    invoke(
        svc,
        "design",
        json_bytes(
            dict(
                project_id=project_id,
                expected_sha256=response["model_sha256"],
                commands=config["commands"],
            )
        ),
    )

    def trace(**options):
        return invoke(
            svc, "connectivity", json_bytes(dict(project_id=project_id, **options))
        )

    return trace, svc


def test_contact_trace_modes_and_state_sequence(tmp_path):
    data = sample()
    trace, service = machine(tmp_path, data)
    ends = dict(start="supply-plus", end="starter-A1")
    assert not trace(**ends)["connected"]
    assert trace(**ends, mode="functional")["connected"]
    with pytest.raises(ValueError, match="EXPLICIT_STATE_REQUIRED"):
        trace(**ends, mode="conducting")
    for event, expected in [
        ([], False),
        (["start"], True),
        (["starter"], True),
        (["stop", "starter"], False),
        (["overload", "start"], False),
    ]:
        result = trace(**ends, mode="conducting", operated=event)
        assert result["connected"] == expected
        if event == ["starter"]:
            assert "path/hold" in [x["link"] for x in result["path"]]
    assert not trace(start="starter-A1", end="starter-A2", mode="functional")[
        "connected"
    ]
    report = trace(mode="holding", circuit=data["test"])
    assert report["states"] == 16 and report["status"] == "PASS"
    assert [s["energized"] for s in report["sequence"]] == [
        False,
        True,
        True,
        False,
        False,
        True,
        False,
        False,
        True,
        False,
        False,
    ]
    with pytest.raises(ValueError, match="UNKNOWN_MECHANISM"):
        trace(**ends, mode="conducting", operated=["unlisted"])
    assert service.workspace.read(data["create"]["project_id"])[0].revision == 2
    rules = service.validate(data["create"]["project_id"], scope="electrical")["rules"]
    assert any(r["code"] == "HOLDING_LOGIC" and r["status"] == "PASS" for r in rules)


@pytest.mark.parametrize(
    ("fault", "expected"),
    [
        ("return", "MISSING_COIL_RETURN"),
        ("stop", "CONTACT_LOGIC_MISMATCH"),
        ("series", "HOLD_NOT_PARALLEL"),
        ("wrong", "HOLDING_OPERATOR_MISMATCH"),
    ],
)
def test_holding_faults(tmp_path, fault, expected):
    data = sample()
    cmds = data["commands"]
    wires = {z["record"]["id"]: z["record"] for z in cmds if z.get("table") == "wires"}
    if fault == "return":
        cmds[:] = [c for c in cmds if c.get("record") is not wires["return"]]
    if fault == "stop":
        wires["offFeed"]["b"] = "start-13"
        wires["offFeed"]["net"] = "enabled"
    if fault == "series":
        cmds[:] = [c for c in cmds if c.get("record") is not wires["bypassIn"]]
        wires["bypassOut"].update(a="start-14", b="starter-13")
        wires["tripIn"].update(a="starter-14", net="series")
        cmds.append(
            dict(
                op="upsert",
                table="nets",
                record=dict(id="series", potential="plus", source="example"),
            )
        )
    if fault == "wrong":
        data["test"]["hold"] = "starter1"
    trace, service = machine(tmp_path, data)
    if fault != "wrong":
        rules = service.validate(data["create"]["project_id"], scope="electrical")[
            "rules"
        ]
        assert any(
            r["code"] == "HOLDING_LOGIC" and r["status"] == "FAIL" for r in rules
        )
    if fault == "wrong":
        with pytest.raises(ValueError, match=expected):
            trace(mode="holding", circuit=data["test"])
    else:
        report = trace(mode="holding", circuit=data["test"])
        assert report["status"] == "FAIL" and expected in report["violations"]


def test_other_coil_same_looking_contacts_rejected(tmp_path):
    data = sample()
    cmds = data["commands"]
    cmds[-1]["value"]["mechanisms"].append(
        dict(
            id="second", kind="coil", device="other", source="example", coil="othercoil"
        )
    )
    for table, records in {
        "devices": [dict(id="other", tag="K2", kind="relay", enclosure="cabinet")],
        "ports": [
            dict(id="otherA", label="A1", device="other", role="positive"),
            dict(id="otherB", label="A2", device="other", role="return"),
        ],
        "device_paths": [dict(id="othercoil", a="otherA", b="otherB", kind="coil")],
    }.items():
        cmds.extend(
            dict(op="upsert", table=table, record=dict(r, source="example"))
            for r in records
        )
    trace, _ = machine(tmp_path, data)
    with pytest.raises(ValueError, match="HOLDING_OPERATOR_MISMATCH"):
        trace(mode="holding", circuit=dict(data["test"], coil="othercoil"))
