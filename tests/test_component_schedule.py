"""Mixed electrical and printable evidence on small, unrelated inputs."""

from pathlib import Path

import pytest
from pypdf import PdfReader
from test_behavior import machine

from panodraw_mcp.engineering import graph, reachable
from panodraw_mcp.scene import make_scene


def fixture(symbol="indicator"):
    commands = []

    def add(table, ref, **v):
        if table != "sources":
            v["source"] = "spec"
        commands.append(dict(op="upsert", table=table, record=dict(id=ref, **v)))

    add("sources", "spec", kind="synthetic", title="Training panel", reference="test")
    for k, kind, loc in (
        ("box", "supply", "J"),
        ("light", "load", "R"),
        ("controller", "plc", "J"),
        ("in", "plc", "J"),
        ("out", "plc", "J"),
    ):
        add(
            "devices",
            k,
            tag="Z20" if k == "light" else k.upper(),
            kind=kind,
            enclosure=loc,
        )
    add("functions", "mode", title="Mode", family="status")
    add("cables", "trail", tag="WX")
    add("cables", "future", tag="WI")
    add("cores", "idle", cable="trail", label="K3", spare=True)
    add("cores", "unknown", cable="trail", label="K4")
    for n, role in enumerate(("positive", "return"), 1):
        pin = str(n)
        add("cores", "c" + pin, cable="trail", label="K" + pin)
        add("potentials", role, label=role, role=role)
        add("nets", role, potential=role)
        add("ports", "u" + pin, device="box", label="B" + pin, role=role)
        add("ports", "v" + pin, device="light", label="T" + pin, role=role)
        add(
            "wires",
            "lead" + pin,
            function="mode",
            a="u" + pin,
            b="v" + pin,
            number=pin,
            cable="trail",
            core="c" + pin,
            net=role,
        )
    commands.append(dict(op="coupling", value={}))
    if symbol:
        commands.append(
            dict(
                op="symbols",
                value=dict(
                    bindings=[
                        dict(
                            target="device",
                            id="light",
                            symbol=symbol,
                            ports={"a": "v1", "b": "v2"},
                            source="spec",
                        )
                    ]
                ),
            )
        )
    commands.append(
        dict(
            op="declarations",
            value=dict(
                module_buses=[
                    dict(
                        id="local",
                        interface="Local expansion",
                        devices=["controller", "out", "in"],
                        source="spec",
                    )
                ]
            ),
        )
    )
    return dict(
        create=dict(
            operation="create",
            project_id="tiny",
            title="Testing",
            document="WIRING",
            project_version="v2",
            issue_date="2026-02-14",
        ),
        commands=commands,
    )


@pytest.mark.parametrize("symbol", ["indicator", "braking-resistor"])
def test_load_is_not_an_electrical_short_and_schedules_preserve_order(tmp_path, symbol):
    _, svc = machine(tmp_path, fixture(symbol))
    p, h = svc.workspace.read("tiny")
    assert "v2" not in reachable(graph(p), "v1")
    (pg,) = make_scene(p)
    glyphs = [s for s in pg.shapes if s.identity == "light"]
    assert [(s.symbol, s.role) for s in glyphs] == [(symbol, "inline-load")]
    assert {"T1", "T2", "Z20"} <= {label.text for label in pg.labels}
    result = svc.drawing(p.id, "build", "proof", h)
    report = svc.reports(p.id, "module_bus")["rows"]
    assert [r["device"] for r in report] == ["controller", "out", "in"]
    assert [r["position"] for r in report] == [1, 2, 3]
    assert (
        svc.verify(p.id, "proof")["profiles"]["TECHNICAL"]["plot_audit"]["tables"][
            "module_bus"
        ]
        == 3
    )
    text = "\n".join(
        page.extract_text() for page in PdfReader(Path(result["project_pdf"])).pages
    )
    assert "LOCAL MODULE ORDER" in text and "CABLE AND CORE PLAN" in text
    assert (
        "Spare" in text
        and text.count("Unassigned") == 2
        and {"K3", "K4", "WI"} <= set(text.splitlines())
    )
    module_cells = text.split("LOCAL MODULE ORDER")[-1].splitlines()
    assert module_cells.index("OUT") < module_cells.index("IN")


def test_same_sheet_device_references_and_no_implicit_lamp(tmp_path):
    cfg = fixture(None)
    for cmd in cfg["commands"]:
        if cmd.get("table") == "devices" and cmd["record"]["id"] == "light":
            cmd["record"]["kind"] = "drive"
        if cmd.get("table") == "wires" and cmd["record"]["id"] == "lead2":
            cmd["record"]["function"] = "output"
    cfg["commands"].append(
        dict(
            op="upsert",
            table="functions",
            record=dict(id="output", family="status", title="Output", source="spec"),
        )
    )
    _, svc = machine(tmp_path, cfg)
    project, h = svc.workspace.read("tiny")
    (pg,) = make_scene(project)
    assert not any(s.symbol == "indicator" for s in pg.shapes)
    refs = [t for t in pg.labels if t.text.startswith("D /")]
    assert len(refs) == 2 and refs[0].target_xy == refs[1].reference_xy
    assert refs[0].reference_xy == refs[1].target_xy
    svc.drawing(project.id, "build", "proof", h)
    assert svc.verify(project.id, "proof")["status"] == "PASS"


@pytest.mark.parametrize(
    "field,value,code",
    [
        ("devices", ["controller", "light"], "MODULE_BUS_CROSSES"),
        ("devices", ["in", "absent"], "UNKNOWN_MODULE_BUS_DEVICE"),
        ("devices", ["in", "in"], "module bus device"),
        ("source", "absent", "MODULE_BUS_SOURCE_REQUIRED"),
    ],
)
def test_invalid_module_order(tmp_path, field, value, code):
    cfg = fixture()
    cfg["commands"][-1]["value"]["module_buses"][0][field] = value
    with pytest.raises(ValueError, match=code):
        machine(tmp_path, cfg)


@pytest.mark.parametrize(
    "ref,field,value,code",
    [
        ("idle", "cable", "absent", "UNKNOWN_REFERENCE"),
        ("c1", "spare", True, "SPARE_CORE_ASSIGNED"),
    ],
)
def test_spares_are_not_inferred_or_used(tmp_path, ref, field, value, code):
    cfg = fixture()
    for cmd in cfg["commands"]:
        if cmd.get("table") == "cores" and cmd["record"]["id"] == ref:
            cmd["record"][field] = value
    with pytest.raises(ValueError, match=code):
        machine(tmp_path, cfg)
