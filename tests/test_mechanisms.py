"""Source-declared operation must survive revisions and reject crossed ownership."""

from copy import deepcopy

import pytest

from panodraw_mcp.cli import invoke
from panodraw_mcp.engineering import check
from panodraw_mcp.project_codec import decode_project
from panodraw_mcp.service import Panodraw
from panodraw_mcp.store import Workspace, json_bytes
from panodraw_mcp.symbols import Symbols


def panel():
    data = dict(
        schema_version="panodraw.project/v2",
        id="machine",
        title="Unit",
        document="TEST",
        issue_date="2026-01-01",
        sources=[
            dict(id="training", kind="synthetic", title="Review", reference="Test")
        ],
        devices=[],
        ports=[],
        device_paths=[],
        nets=[],
        wires=[],
        potentials=[],
        functions=[dict(id="feed", family="power", title="Motor", source="training")],
    )

    def add(table, **values):
        data[table].append(dict(source="training", **values))

    for name, kind in [
        ("over", "protection"),
        ("starter", "contactor"),
        ("supply", "supply"),
    ]:
        add("devices", id=name, tag=name.upper(), kind=kind, enclosure="panel")
    for owner, kinds in [
        ("over", ["breaker"] * 3 + ["normally_closed", "normally_open"]),
        ("starter", ["normally_open"] * 4 + ["coil"]),
    ]:
        for number, kind in enumerate(kinds):
            key = f"{owner}{number}"
            for suffix in "ab":
                add(
                    "ports",
                    id=key + suffix,
                    device=owner,
                    label=str(number) + suffix,
                    role="line",
                )
            add("device_paths", id=key, a=key + "a", b=key + "b", kind=kind)
    for i in range(3):
        phase = f"phase{i}"
        add("potentials", id=phase, role="line", label=phase, phase=phase)
        add("nets", id=phase, potential=phase)
        add("ports", id=phase, device="supply", role="line", label=phase)
        add("wires", id=phase, net=phase, a=phase, b=f"over{i}a", function="feed")
    data["coupling"] = dict(
        mechanisms=[
            dict(
                id="trip",
                kind="thermal",
                device="over",
                source="training",
                main=["over0", "over1", "over2"],
                auxiliary=["over3", "over4"],
            ),
            dict(
                id="act",
                kind="coil",
                device="starter",
                source="training",
                coil="starter4",
                main=["starter0", "starter1", "starter2"],
                auxiliary=["starter3"],
            ),
        ],
        assignments=[
            dict(port=f"over{i}a", phase=f"phase{i}", device="over", source="training")
            for i in range(3)
        ],
    )
    return data


def test_one_owner_and_no_implicit_actuator(tmp_path):
    data = panel()
    coupling = data.pop("coupling")
    p = decode_project(json_bytes(data))
    unbound = {x.id: Symbols(p).path(x).id for x in p.device_paths}
    assert unbound["over3"] == "nc-contact"
    assert unbound["over0"] == "protection-unresolved"
    rules = check(p, "electrical")["rules"]
    assert any(
        r["status"] == "NOT_RUN" and "MECHANISM_UNRESOLVED" in r.values() for r in rules
    )
    ws = Workspace(tmp_path)
    _, before = ws.create(p)
    svc = Panodraw(ws)
    cmd = dict(
        project_id=p.id,
        expected_sha256=before,
        commands=[dict(op="coupling", value=coupling)],
    )
    result = invoke(svc, "design", json_bytes(cmd))
    revised, after = ws.read(p.id)
    assert after == result["model_sha256"] and before != after
    assert len(revised.devices) == 3
    assert svc.revision(p.id, operation="diff", older_sha256=before)["coupling_changed"]
    lookup = Symbols(revised)
    paths = {path.id: lookup.path(path).id for path in revised.device_paths}
    assert paths["over3"] == "thermal-nc" and paths["over4"] == "no-contact"
    assert paths["over0"] == "thermal-overload"
    assert paths["starter0"] == "contactor" and paths["starter3"] == "no-contact"
    with pytest.raises(ValueError, match="STALE_MODEL"):
        invoke(svc, "design", json_bytes(cmd))
    bad = deepcopy(cmd)
    bad["expected_sha256"] = after
    bad["commands"][0]["value"]["mechanisms"][1]["coil"] = "over3"
    with pytest.raises(ValueError, match="MECHANISM_PATH"):
        invoke(svc, "design", json_bytes(bad))
    assert ws.read(p.id)[1] == after
    assert list(ws.history(revised, after))[-1] == (p, before)


@pytest.mark.parametrize(
    ("mutate", "error"),
    [
        (lambda op: op.update(device="starter"), "MECHANISM_OWNER"),
        (lambda op: op.update(coil="starter4"), "MECHANISM_COIL"),
        (lambda op: op.update(auxiliary=["over2"]), "MECHANISM_PATH_REUSED"),
        (lambda op: op.update(main=["over3"]), "MECHANISM_PATH_MISMATCH"),
        (lambda op: op.update(auxiliary=["starter3"]), "MECHANISM_PATH_MISMATCH"),
        (lambda op: op.update(source="absent"), "UNKNOWN"),
        (lambda op: op.update(kind="fuse"), "FUSE_AUXILIARY"),
    ],
)
def test_reject_misbound_paths(mutate, error):
    data = panel()
    mutate(data["coupling"]["mechanisms"][0])
    with pytest.raises(ValueError, match=error):
        decode_project(json_bytes(data))


def test_phase_swaps_and_unsupported_physical_claims():
    data = panel()
    first, second, *_ = data["wires"]
    first["b"], second["b"] = second["b"], first["b"]
    with pytest.raises(ValueError, match="PHASE_ASSIGNMENT_MISMATCH"):
        decode_project(json_bytes(data))
    data = panel()
    data["coupling"]["assignments"][0]["pin"] = "slot"
    with pytest.raises(ValueError, match="PHASE_ASSIGNMENT_PIN"):
        decode_project(json_bytes(data))
    data = panel()
    data["sources"][0]["kind"] = "calculator"
    with pytest.raises(ValueError, match="MECHANISM_EVIDENCE_REQUIRED"):
        decode_project(json_bytes(data))


def test_v1_shape_remains_closed():
    data = panel()
    data["schema_version"] = "panodraw.project/v1"
    data.pop("coupling")
    with pytest.raises(ValueError, match="INVALID_DEVICE_PATH"):
        decode_project(json_bytes(data))
