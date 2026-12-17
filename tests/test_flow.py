import ezdxf
import pytest
from test_behavior import machine, sample

from panodraw_mcp.output import APPID, LAYERS, inspect_dxf, inspect_layout, make_dxf
from panodraw_mcp.scene import make_scene


def build_input(count):
    config = sample()
    commands = config["commands"]
    records = [cmd for cmd in commands if cmd["op"] == "upsert"]
    coupling = commands[-1]["value"]
    common = {"supply", "example"}
    common.update(
        c["record"]["id"]
        for c in records
        if c["table"] == "ports" and c["record"]["device"] == "supply"
    )
    common.update(
        c["record"]["net"]
        for c in records
        if c["table"] == "wires"
        and c["record"]["a"] in common
        or c["table"] == "wires"
        and c["record"]["b"] in common
    )
    common.update(c["record"]["id"] for c in records if c["table"] == "potentials")

    def duplicate(value, prefix, key):
        if isinstance(value, list):
            return [duplicate(x, prefix, key) for x in value]
        if isinstance(value, dict):
            return {k: duplicate(v, prefix, k) for k, v in value.items()}
        if (
            key
            in {
                "op",
                "table",
                "kind",
                "role",
                "position",
                "label",
                "family",
                "title",
                "source",
                "phase",
                "enclosure",
                "pe_origin",
                "phase_count",
            }
            or value in common
            or value is None
        ):
            return value
        return prefix + value

    for i in range(1, count):
        prefix = f"g{i}"
        for c in records:
            if c["record"]["id"] not in common or c["table"] == "wires":
                copied = duplicate(c, prefix, None)
                copied["record"]["id"] = prefix + c["record"]["id"]
                commands.insert(-1, copied)
        original = sample()["commands"][-1]["value"]
        for name, rows in original.items():
            coupling[name].extend(duplicate(rows, prefix, None))
    return config


@pytest.mark.parametrize("reverse", [False, True])
def test_multi_function_shared_supplies(tmp_path, reverse):
    config = build_input(5)
    if reverse:
        config["commands"].reverse()
        for cmd in config["commands"]:
            if cmd.get("table") == "wires":
                rec = cmd["record"]
                rec["a"], rec["b"] = rec["b"], rec["a"]
    _, service = machine(tmp_path, config)
    pid = config["create"]["project_id"]
    p, sha = service.workspace.read(pid)
    service.numbering(pid, sha)
    p, sha = service.workspace.read(pid)
    pages = make_scene(p)
    assert len(pages) > 2
    assert any(s.symbol == "potential-rail" for page in pages for s in page.shapes)
    assert sum(s.role == "motor" for page in pages for s in page.shapes) == 5
    ports = {p.id: p for p in p.ports}
    tags = {d.id: d.tag for d in p.devices}
    drops = 0
    for page in pages:
        printed = {label.text for label in page.labels}
        for shape in page.shapes:
            if shape.symbol in {"potential", "potential-rail"}:
                port = ports[shape.identity]
                assert (
                    f"{tags[port.device]}:{port.physical_pin or port.label}" in printed
                )
        for shape in page.shapes:
            if shape.symbol != "potential-rail":
                continue
            tip = shape.xy(shape.parts[-1].b)
            assert any(
                (edge.start == shape.identity and edge.a == tip)
                or (edge.end == shape.identity and edge.b == tip)
                for edge in page.strokes
                if edge.kind == "wire"
            )
            if shape.identity == "supply-common":
                drops += 1
    assert drops >= 4
    inspect_layout(pages)
    service.drawing(pid, operation="build", build_id="multi", expected_sha256=sha)
    assert service.verify(pid, "multi")["status"] == "PASS"


def test_device_and_path_ids_have_separate_coverage(tmp_path):
    data = sample()
    commands = data["commands"]
    commands[-1]["value"]["mechanisms"].append(
        dict(id="alarm", device="alarm", kind="coil", source="example", coil="motor")
    )
    for table, row in [
        ("devices", dict(id="alarm", tag="AL", kind="relay", enclosure="cabinet")),
        ("ports", dict(device="alarm", id="alarmA", label="A1", role="positive")),
        ("ports", dict(device="alarm", id="alarmB", label="A2", role="return")),
        ("device_paths", dict(id="motor", a="alarmA", b="alarmB", kind="coil")),
    ]:
        commands.append(
            dict(op="upsert", table=table, record=dict(row, source="example"))
        )
    _, service = machine(tmp_path, data)
    with pytest.raises(ValueError, match="FLOW_UNDRAWN_PATHS motor"):
        service.drawing(data["create"]["project_id"])


def test_long_identity_refused_during_plan(tmp_path):
    data = sample()
    data["create"]["document"] = "W" * 120
    _, svc = machine(tmp_path, data)
    with pytest.raises(ValueError, match="DOCUMENT_FIELD_TOO_LONG"):
        svc.drawing(data["create"]["project_id"])
    assert not (
        tmp_path / "projects" / data["create"]["project_id"] / "builds"
    ).exists()


@pytest.mark.parametrize("paper", ["A3", "A4"])
def test_flow_is_derived_from_graph(tmp_path, paper):
    config = sample()
    config["create"]["profile"]["paper"] = paper

    def layout(folder):
        _, svc = machine(folder, config)
        pid = config["create"]["project_id"]
        _, h = svc.workspace.read(pid)
        svc.numbering(pid, h)
        project, _ = svc.workspace.read(pid)
        pages = make_scene(project)
        inspect_layout(pages)
        assert len(pages) == 2 and all(p.composed for p in pages)
        assert {g.identity for g in pages[1].shapes if g.role == "contact-image"} == {
            "starter1",
            "starter2",
            "starter3",
            "hold",
        }
        for pg in pages:
            assert any(t.rotation == 90 and t.text.isdecimal() for t in pg.labels)
            assert {t.text for t in pg.labels if t.y < 18} == {
                str(i) for i in range(1, 11)
            }
            assert {t.text for t in pg.labels if t.y > pg.height - 18} == {
                str(i) for i in range(1, 11)
            }
        assert sum(s.symbol == "motor-3ph-pe" for p in pages for s in p.shapes) == 1
        assert len([x for p in pages for x in p.labels if x.target_page]) == 6
        assert [
            s.identity for s in pages[0].shapes if s.symbol == "thermal-housing"
        ] == ["overload"]
        assert [s.identity for s in pages[0].shapes if s.role == "contact-image"] == [
            "trip"
        ]
        assert [s.symbol for s in pages[0].shapes if s.role == "contact-image"] == [
            "nc-contact"
        ]
        assert len(pages[1].junctions) == 2
        for point in pages[1].junctions:
            pins = [
                k
                for s in pages[1].strokes
                if s.kind == "wire"
                for k, xy in ((s.start, s.a), (s.end, s.b))
                if xy == point
            ]
            assert len(pins) == 2 and len(set(pins)) == 1
        assert not any(x.text.startswith("F-") for p in pages for x in p.labels)
        assert sum(s.kind == "wire" for p in pages for s in p.strokes) == len(
            project.wires
        )
        return [[(s.identity, s.symbol, s.origin) for s in p.shapes] for p in pages]

    first = layout(tmp_path / "a")
    config["commands"].reverse()
    for cmd in config["commands"]:
        rec = cmd.get("record", {})
        if cmd.get("table") == "wires":
            rec["a"], rec["b"] = rec["b"], rec["a"]
        if "tag" in rec:
            rec["tag"] = "Z" + rec["tag"]
    assert first == layout(tmp_path / "b")


def test_thermal_mirror_uses_project_ports_and_cable_ink_follows_wires(tmp_path):
    data = sample()
    for command in data["commands"]:
        rec = command.get("record", {})
        if command.get("table") == "ports" and rec["label"] in {"95", "96"}:
            rec["label"] = {"95": "T1", "96": "T2"}[rec["label"]]
        if command.get("table") == "wires" and rec["id"] == "motor1":
            del rec["cable"], rec["core"]
    _, svc = machine(tmp_path, data)
    project, _ = svc.workspace.read(data["create"]["project_id"])
    power, control = make_scene(project)
    inspect_layout([power, control])
    for pg in (power, control):
        captions = {label.text for label in pg.labels}
        assert {"T1", "T2"} <= captions
        assert {"95", "96"}.isdisjoint(captions)
    path = tmp_path / "power.dxf"
    make_dxf(path, power)
    inspect_dxf(path, power)
    doc = ezdxf.readfile(path)
    lines = {
        e.get_xdata(APPID)[0].value: e
        for e in doc.modelspace().query("LINE")
        if e.dxf.layer == LAYERS["wire"]
    }
    assert {k for k, e in lines.items() if e.dxf.lineweight == 140} == {
        "motor2",
        "motor3",
        "motorPE",
    }
    assert lines["motor1"].dxf.lineweight == 25
    lines["motorPE"].dxf.lineweight = 25
    doc.saveas(path)
    with pytest.raises(ValueError, match="DXF_PEN_MISMATCH"):
        inspect_dxf(path, power)


def test_hollow_or_missing_branch_dots_are_rejected(tmp_path):
    data = sample()
    _, svc = machine(tmp_path, data)
    project, _ = svc.workspace.read(data["create"]["project_id"])
    _, page = make_scene(project)
    path = tmp_path / "control.dxf"
    make_dxf(path, page)
    inspect_dxf(path, page)
    doc = ezdxf.readfile(path)
    dots = doc.modelspace().query("LWPOLYLINE")
    assert len(dots) == 2
    dots[0].dxf.const_width = 0
    doc.saveas(path)
    with pytest.raises(ValueError, match="DXF_JUNCTION_STYLE_MISMATCH"):
        inspect_dxf(path, page)
    doc.modelspace().delete_entity(dots[0])
    doc.saveas(path)
    with pytest.raises(ValueError, match="DXF_JUNCTION_MISMATCH"):
        inspect_dxf(path, page)
