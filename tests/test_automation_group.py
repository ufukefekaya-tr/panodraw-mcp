"""No live hardware. The functional inputs are explicit simulated decisions."""

import pytest

from panodraw_mcp.cli import invoke
from panodraw_mcp.engineering import check
from panodraw_mcp.service import Panodraw
from panodraw_mcp.store import Workspace, json_bytes


def lead(pos, label):
    return dict(position=str(pos), core=str(pos), field_label=label)


def axis(i, kind, panel):
    return dict(
        id=f"axis{i}",
        title=f"Eksen {i}",
        enclosure=panel,
        field="Machine",
        kind=kind,
        protection="fuse" if kind == "vfd" else "breaker",
        protection_tag=f"F{i}" if kind == "vfd" else f"QF{i}",
        drive_tag=f"U{i}",
        motor_tag=f"M{i}",
        supply_tag=f"G{i}",
        supply_v=400,
        strip_tag=f"XM{i}",
        cable_tag=f"WM{i}",
        drive_earth="PE",
        three_phase=[
            dict(**lead(n, label), inlet=f"L{n}", outlet=label)
            for n, label in enumerate("UVW", 1)
        ],
        earth=lead("PE", "PE"),
        feedback=dict(
            drive_label="FB", motor_label="ENC", cable_tag=f"WE{i}", source="study"
        )
        if kind == "servo"
        else None,
    )


def circuit(i, kind, pin, address, caption):
    return dict(
        id=f"io{i}",
        title=caption,
        direction=kind,
        kind={"DI": "sensor", "DO": "valve", "AI": "sensor", "AO": "actuator"}[kind],
        field="Machine",
        field_tag=f"YV{i}" if kind == "DO" else f"B{i}",
        strip_tag=f"X{i}",
        cable_tag=f"W{i}",
        plc="cpu",
        channel_label=pin,
        address=address,
        address_source="study" if address else None,
        signal=lead(1, {"DI": "OUT", "DO": "+", "AI": "OUT+", "AO": "IN+"}[kind]),
        reference=lead(2, {"DI": "0V", "DO": "-", "AI": "OUT-", "AO": "IN-"}[kind]),
        positive=lead(3, "+DC") if kind == "DI" else None,
        analog_common="ACOM" if kind.startswith("A") else None,
    )


def group(key, **items):
    return dict(
        op="automation",
        request=dict(version="automation/v1", id=key, source="study", **items),
    )


def example():
    return group(
        "station",
        controllers=[
            dict(
                id="cpu",
                tag="A1",
                enclosure="P1",
                supply_tag="DC1",
                control_v=24,
                input_common="C1",
                output_common="C2",
            )
        ],
        circuits=[
            circuit(4, "DI", "X1", "X001", "Parça var"),
            circuit(5, "DO", "Y1", "Y001", "İtici valfi"),
            circuit(6, "AI", "AD1V", "DF1", "Basınç"),
            circuit(7, "AO", "DA1V", "DF3", "Debi ayarı"),
        ],
        axes=[axis(5, "vfd", "P1"), axis(6, "servo", "P2")],
        nodes=[dict(id="net1", enclosure="P1", tag="N1")],
        links=[
            dict(
                id="trunk",
                title="P1 - P2",
                cable_tag="WN1",
                protocol="ethercat",
                a=dict(
                    device="net1", label="OUT", interface="ethercat_out", source="study"
                ),
                b=dict(
                    device="axis6", label="IN", interface="ethercat_in", source="study"
                ),
            )
        ],
    )


def extension():
    return group(
        "added",
        circuits=[circuit(1, "DI", "X2", "X002", "Kapak konumu")],
        axes=[axis(1, "servo", "P2")],
    )


def send(s, state, *cmds):
    return invoke(
        s,
        "design",
        json_bytes(
            dict(
                project_id="cell", expected_sha256=state["model_sha256"], commands=cmds
            )
        ),
    )


def create(folder):
    svc = Panodraw(Workspace(folder))
    state = svc.project(
        operation="create",
        project_id="cell",
        project_version="v2",
        title="Cell",
        document="AUT",
    )
    return svc, send(
        svc,
        state,
        dict(
            op="upsert",
            table="sources",
            record=dict(
                id="study",
                title="Test fixture",
                reference="Simulated operator",
                kind="user_decision",
            ),
        ),
    )


def test_round_trip(tmp_path):
    s, state = create(tmp_path)
    state = send(s, state, example())
    original, _ = s.workspace.read("cell")
    assert len(original.terminals) == 17
    state = send(s, state, extension())
    project, sha = s.workspace.read("cell")
    assert sha == state["model_sha256"]
    for name in (
        "cables",
        "cores",
        "channels",
        "wires",
        "ports",
        "network_segments",
        "terminals",
    ):
        assert all(r in getattr(project, name) for r in getattr(original, name))
    assert check(project, "connectivity")["status"] == "PASS"
    assert "axis6-review" in state["open_requirements"]
    assert not state["construction_release"]


@pytest.mark.parametrize(
    "change,reason",
    [
        (lambda r: r["circuits"][1].update(address="x001"), "DUPLICATE"),
        (
            lambda r: r["circuits"][0].update(address_source=None),
            "ADDRESS_EVIDENCE_REQUIRED",
        ),
        (lambda r: r["links"][0]["a"].update(source="missing"), "UNKNOWN_REFERENCE"),
        (
            lambda r: r["links"][0]["a"].update(label="CN?"),
            "AUTOMATION_ENDPOINT_REQUIRED",
        ),
        (
            lambda r: r["axes"][1]["feedback"].update(motor_label="PIN?"),
            "AUTOMATION_ENDPOINT_REQUIRED",
        ),
        (
            lambda r: r["links"][0]["b"].update(interface="ethercat_out"),
            "NETWORK_INTERFACE_MISMATCH",
        ),
        (lambda r: r["axes"][1].update(feedback=None), "SERVO_FEEDBACK"),
        (lambda r: r["axes"][1]["three_phase"][2].update(outlet="U"), "DUPLICATE"),
        (lambda r: r["circuits"][0].update(kind="actuator"), "FIELD_DIRECTION"),
        (
            lambda r: r["circuits"][3].update(analog_common=None),
            "ANALOG_REFERENCE_REQUIRED",
        ),
        (
            lambda r: r["circuits"][2].update(address_source="absent"),
            "UNKNOWN_REFERENCE",
        ),
    ],
)
def test_invalid_request(tmp_path, change, reason):
    s, state = create(tmp_path)
    cmd = example()
    change(cmd["request"])
    with pytest.raises(ValueError, match=reason):
        send(s, state, cmd)
    assert s.workspace.read("cell")[1] == state["model_sha256"]


def test_reject_drift_and_keep_revision(tmp_path):
    s, state = create(tmp_path)
    state = send(s, state, example())
    p, sha = s.workspace.read("cell")

    def change(table, key, **changes):
        row = next(x.model_dump(mode="json") for x in getattr(p, table) if x.id == key)
        row.update(changes)
        return dict(op="upsert", table=table, record=row)

    for cmd in (
        change("ports", "axis6-enc-b", device="axis5-motor"),
        change("devices", "cpu", service_state="unused"),
        change("channels", "io4", spare=True),
        dict(
            op="upsert",
            table="channels",
            record=dict(
                id="extra",
                port="cpu-plus-com",
                direction="AI",
                address="X999",
                address_source="study",
                name="extra",
                source="study",
            ),
        ),
        dict(
            op="upsert",
            table="cores",
            record=dict(
                id="extra", label="SPARE", cable="io5", source="study", spare=True
            ),
        ),
        change("channels", "io5", direction="DI"),
        change("wires", "io4-ref-b", a="io4-ref-field", b="io4-ref-out"),
        change("wires", "axis6-U-b", a="axis6-U-field", b="axis6-U-out"),
        change("ports", "trunk-a", source="inactive"),
        dict(op="remove", table="wires", id="io7-ref-b"),
        dict(op="declarations", value=dict(source_classes={"study": "derived"})),
    ):
        with pytest.raises(ValueError):
            send(s, state, cmd)
        assert s.workspace.read("cell")[1] == sha


def test_request_scope_is_not_silently_expanded(tmp_path):
    s, state = create(tmp_path)
    brief = dict(
        op="request",
        intent=dict(id="io", text="I/O", source="study", families=["plc_io"]),
    )
    cmd = example()
    cmd["request"]["intent_id"] = "io"
    with pytest.raises(ValueError, match="AUTOMATION_INTENT_MISMATCH"):
        send(s, state, brief, cmd)
    assert s.workspace.read("cell")[1] == state["model_sha256"]


def test_do_not_infer_address(tmp_path):
    s, state = create(tmp_path)
    cmd = example()
    cmd["request"]["circuits"][0].update(address=None, address_source=None)
    res = send(s, state, cmd)
    assert "io4-address" in res["open_requirements"]
    assert (
        next(c for c in s.workspace.read("cell")[0].channels if c.id == "io4").address
        is None
    )


def test_endpoint_evidence_rechecked_on_subsequent_commits(tmp_path):
    s, state = create(tmp_path)
    cmd = example()
    cmd["request"]["links"][0]["a"]["source"] = "net"
    evidence = dict(
        id="net",
        kind="user_decision",
        reference="Functional test",
        title="Network decision",
    )
    state = send(s, state, dict(op="upsert", table="sources", record=evidence), cmd)
    evidence.update(kind="manufacturer", document_sha256="f" * 64)
    with pytest.raises(ValueError, match="AUTOMATION_DOCUMENT net MISSING_FILE"):
        send(s, state, dict(op="upsert", table="sources", record=evidence))
    assert s.workspace.read("cell")[1] == state["model_sha256"]


def test_two_independent_plcs_share_addresses_until_on_local_bus(tmp_path):
    s, state = create(tmp_path)
    first = example()["request"]["controllers"][0]
    second = {**first, "id": "second", "tag": "A2", "supply_tag": "DC2"}
    points = [
        circuit(i, "DI", "I1", "X0.0" if i == 1 else "x0.0", "S" + str(i))
        for i in [1, 2]
    ]
    points[1]["plc"] = "second"
    state = send(s, state, group("cell", controllers=[first, second], circuits=points))
    bus = dict(
        id="bus", interface="backplane", devices=["cpu", "second"], source="study"
    )
    with pytest.raises(ValueError, match="MODULE_BUS_ADDRESS_CONFLICT"):
        send(s, state, dict(op="declarations", value=dict(module_buses=[bus])))
    assert s.workspace.read("cell")[1] == state["model_sha256"]


def test_ethernet_endpoints_not_inferred(tmp_path):
    s, state = create(tmp_path)
    r = example()["request"]
    link = r["links"][0]
    link.update(protocol="ethernet")
    link["a"].update(interface="ethernet", label="LAN1")
    link["b"].update(interface="ethernet", device="net2", label="LAN2")
    nodes = [*r["nodes"], dict(id="net2", enclosure="P2", tag="N2")]
    send(s, state, group("lan", nodes=nodes, links=[link]))
    p, _ = s.workspace.read("cell")
    assert [(wire.a, wire.b) for wire in p.wires] == [("trunk-a", "trunk-b")]
    assert all(not port.physical_pin for port in p.ports)


@pytest.mark.parametrize(
    "field", ["core", "position", "address", "channel_label", "reference"]
)
def test_unknown_is_not_a_claim(tmp_path, field):
    s, state = create(tmp_path)
    cmd = example()
    point = cmd["request"]["circuits"][0]
    changes = []
    if field in ("position", "core"):
        point["signal"][field] = "?"
    elif field == "reference":
        changes.append(
            dict(
                op="upsert",
                table="sources",
                record=dict(
                    id="study", kind="user_decision", title="TBD", reference="unknown"
                ),
            )
        )
    else:
        point[field] = "PENDING"
    with pytest.raises(ValueError, match="AUTOMATION_"):
        send(s, state, *changes, cmd)
    assert s.workspace.read("cell")[1] == state["model_sha256"]


def test_missing_document(tmp_path):
    from panodraw_mcp.io_profiles import CONFIGURATIONS

    s, state = create(tmp_path)
    cmd = example()
    r = cmd["request"]
    key = next(iter(CONFIGURATIONS))
    spec = CONFIGURATIONS[key]
    r["controllers"][0]["profile"] = dict(
        profile=key, terminals="pins", addresses="map"
    )
    for row in r["circuits"]:
        row["address_source"] = "map"

    def doc(name, digest):
        return dict(
            op="upsert",
            table="sources",
            record=dict(
                id=name,
                kind="manufacturer",
                reference="manual",
                title="manual",
                document_sha256=digest,
            ),
        )

    docs = [doc("pins", spec.pin_digest), doc("map", spec.address_digest)]
    with pytest.raises(ValueError, match="AUTOMATION_DOCUMENT.*MISSING_FILE"):
        send(s, state, *docs, cmd)
    with pytest.raises(ValueError, match="IO_DOCUMENT_MISMATCH"):
        send(s, state, docs[0], doc("map", "2" * 64), cmd)
    r["circuits"][3]["address"] = "DF2"
    with pytest.raises(ValueError, match="IO_CONFIGURATION_MISMATCH"):
        send(s, state, *docs, cmd)
    r["circuits"][3]["channel_label"] = "DA1I"
    with pytest.raises(ValueError, match="IO_POINT"):
        send(s, state, *docs, cmd)
    assert s.workspace.read("cell")[1] == state["model_sha256"]
