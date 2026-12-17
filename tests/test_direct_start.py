"""Blank V2 projects only. Statements below are simulated client decisions."""

import pytest

from panodraw_mcp.behavior import holding_test
from panodraw_mcp.cli import invoke
from panodraw_mcp.engineering import check
from panodraw_mcp.output import inspect_layout
from panodraw_mcp.scene import make_scene
from panodraw_mcp.service import Panodraw
from panodraw_mcp.store import Workspace, json_bytes

ID = "mixing"
DECISIONS = {
    "supply": "400 V three-phase, separate 24 V DC control",
    "protection": "Use the individually declared branch protection and thermal trips",
    "motor": "Three-phase induction loads with field terminals and PE",
    "starter": "Independent three-pole contactors with DC coils",
    "holding": "Momentary start, NC stop, seal via own NO contact",
    "overload": "Open NC on thermal trip and drop the corresponding coil",
    "safety": "Functional study only. Safety system design excluded",
}


def send(service, state, *commands):
    return invoke(
        service,
        "design",
        json_bytes(
            dict(
                project_id=ID,
                expected_sha256=state["model_sha256"],
                commands=commands,
            )
        ),
    )


def propose(tmp_path, count):
    service = Panodraw(Workspace(tmp_path))
    state = service.project(
        operation="create",
        project_id=ID,
        project_version="v2",
        title="Karıştırıcılar",
        document="MX",
    )
    source = dict(
        id="process",
        kind="user_decision",
        title="Study input",
        reference="Simulated confirmed process decisions",
    )
    intent = dict(
        id="agitators",
        text=f"{count} karıştırıcı, bağımsız başlatma ve durdurma",
        families=["direct_start"],
        source="process",
    )
    state = send(
        service,
        state,
        dict(op="upsert", table="sources", record=source),
        dict(op="request", intent=intent),
    )
    answers = dict(
        op="answers",
        intent_id="agitators",
        answers=[
            dict(question=k, value=v, confirmed=True, source="process")
            for k, v in DECISIONS.items()
        ],
    )
    command = dict(
        op="direct_start",
        request=dict(
            version="direct_start/v1",
            id="cell",
            intent_id="agitators",
            source="process",
            enclosure="main",
            field="zone",
            power_supply_tag="G1",
            control_supply_tag="G2",
            power_v=400,
            control_v=24,
            branches=[
                dict(
                    id=f"b{i}",
                    title=f"Karıştırıcı {i}",
                    number=i,
                    protection="breaker" if i % 2 else "fuse",
                    control_protection="fuse",
                )
                for i in range(1, count + 1)
            ],
        ),
    )
    return service, state, answers, command


def ready(tmp_path, count=2):
    service, state, answers, command = propose(tmp_path, count)
    state = send(service, state, answers)
    other = Panodraw(Workspace(tmp_path))
    state = send(other, state, command)
    return other, other.workspace.read(ID)[0], state


@pytest.mark.parametrize("count", [1, 3])
def test_direct_motor_design_from_blank_project(tmp_path, count):
    service, model, state = ready(tmp_path, count)
    assert state["open_requirements"] == []
    assert len(model.coupling.holding) == count
    assert sum(d.kind == "motor" for d in model.devices) == count
    assert len(model.cables) == count
    assert not any(p.physical_pin for p in model.ports)
    assert all(
        holding_test(model, c)["status"] == "PASS" for c in model.coupling.holding
    )
    assert check(model, "connectivity")["status"] == "PASS"
    inspect_layout(make_scene(model))
    saved = service.requirements(ID)["direct_starts"][0]
    assert saved["decision_current"] and len(saved["request"]["branches"]) == count


def test_pending_or_stale_decisions_never_generate_a_partial_group(tmp_path):
    service, state, answers, command = propose(tmp_path, 2)
    with pytest.raises(ValueError, match="DIRECT_START_INPUT_NEEDED"):
        send(service, state, command)
    assert not service.workspace.read(ID)[0].wires
    answers["answers"][0]["deferred"] = True
    pending = send(service, state, answers)
    with pytest.raises(ValueError, match="DIRECT_START_INPUT_NEEDED supply"):
        send(service, pending, command)
    with pytest.raises(ValueError, match="STALE_MODEL"):
        send(service, state, command)
    assert service.workspace.read(ID)[1] == pending["model_sha256"]


def test_decision_change_keeps_old_wires_and_requests_review(tmp_path):
    service, state, answers, command = propose(tmp_path, 1)
    state = send(service, state, answers, command)
    old = service.workspace.read(ID)[0]
    answers["answers"][0]["value"] = "Changing the DC supply requires a new study"
    state = send(service, state, answers)
    assert "cell/direct_start_review" in state["open_requirements"]
    assert not service.requirements(ID)["direct_starts"][0]["decision_current"]
    assert service.workspace.read(ID)[0].wires == old.wires


def test_direct_start_rejects_bad_or_ambiguous_requests(tmp_path):
    service, state, answers, command = propose(tmp_path, 2)
    state = send(service, state, answers)
    req = command["request"]
    b1, b2 = req["branches"]
    for edits in (
        {"version": "direct_start/v0"},
        {"branches": []},
        {"branches": [b1, {**b2, "number": b1["number"]}]},
        {"branches": [b1, {**b2, "id": b1["id"].upper()}]},
        {"control_v": 0},
        {"power_v": -1},
        {"source": "missing"},
        {"intent_id": "missing"},
    ):
        with pytest.raises(ValueError):
            send(service, state, {**command, "request": {**req, **edits}})
    with pytest.raises(ValueError, match="TEMPLATE_ID_COLLISION"):
        send(service, state, command, command)
    assert service.workspace.read(ID)[1] == state["model_sha256"]


def test_two_separate_groups_retain_their_own_circuits(tmp_path):
    service, state, answers, command = propose(tmp_path, 1)
    state = send(service, state, answers, command)
    old = service.workspace.read(ID)[0]
    second = {
        **command["request"],
        "id": "spare",
        "power_supply_tag": "GP",
        "control_supply_tag": "GC",
        "branches": [dict(command["request"]["branches"][0], id="other", number=17)],
    }
    send(service, state, dict(op="direct_start", request=second))
    model, _ = service.workspace.read(ID)
    assert len(model.direct_starts) == len(model.coupling.holding) == 2
    assert {w.id for w in old.wires} < {w.id for w in model.wires}
    assert check(model, "connectivity")["status"] == "PASS"
