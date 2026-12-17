import pytest
from test_behavior import machine, sample

from panodraw_mcp.output import inspect_dxf, inspect_pdf, make_dxf, make_pdf
from panodraw_mcp.scene import Page
from panodraw_mcp.symbols import Symbols, across


def test_motor_anchors_switching_functions_and_output(tmp_path):
    data = sample()
    _, svc = machine(tmp_path, data)
    p, _ = svc.workspace.read(data["create"]["project_id"])
    symbols = Symbols(p)
    (motor,) = symbols.device_glyphs("motor")
    assert motor.symbol.id == "motor-3ph-pe"
    assert motor.ports == {
        "p1": "motor-U",
        "p2": "motor-V",
        "p3": "motor-W",
        "earth": "motor-PE",
    }
    page = Page(1, "study", "Device groups", 420, 297)
    page.shapes.append(motor.symbol.placed(50, 90, identity="motor", role="motor"))
    for n, path in enumerate(p.device_paths):
        x = 35 + n * 18
        page.shapes.append(
            across(symbols.path(path), (x, 200), (x, 189), path.id, path.kind)
        )
    expected = {
        "cutout1": "fuse",
        "overload1": "thermal-overload",
        "starter1": "contactor",
        "off": "pushbutton-nc",
        "on": "pushbutton",
        "hold": "no-contact",
        "trip": "thermal-nc",
        "winding": "relay-coil",
        "guard": "circuit-breaker",
    }
    assert expected.items() <= {s.identity: s.symbol for s in page.shapes}.items()
    pdf, dxf = tmp_path / "symbols.pdf", tmp_path / "symbols.dxf"
    make_pdf(pdf, [page])
    make_dxf(dxf, page)
    inspect_pdf(pdf, [page])
    inspect_dxf(dxf, page)


def test_role_specific_load_and_plc(tmp_path):
    data = sample()
    records = {
        "devices": [
            dict(id="load", tag="YA7", kind="load", enclosure="field"),
            dict(id="plc", tag="A9", kind="plc", enclosure="panel"),
        ],
        "ports": [
            dict(device="load", id="plus", label="L", role="positive"),
            dict(device="load", id="minus", label="R", role="return"),
        ],
        "device_paths": [dict(id="valve", a="plus", b="minus", kind="coil")],
        "channels": [],
    }
    for i, kind in enumerate(["DI", "DO", "AI", "AO"] * 3):
        pin = "channel" + str(i)
        records["ports"].append(dict(device="plc", id=pin, label=pin))
        records["channels"].append(dict(id=pin, port=pin, name=pin, direction=kind))
    data["commands"][-1]["value"]["mechanisms"].append(
        dict(
            id="actuator",
            kind="solenoid",
            device="load",
            coil="valve",
            source="example",
        )
    )
    for table, rows in records.items():
        data["commands"].extend(
            dict(op="upsert", table=table, record=dict(r, source="example"))
            for r in rows
        )
    _, svc = machine(tmp_path, data)
    p, _ = svc.workspace.read(data["create"]["project_id"])
    symbols = Symbols(p)
    assert (
        symbols.path(next(x for x in p.device_paths if x.id == "valve")).id
        == "solenoid"
    )
    zones = symbols.device_glyphs("plc")
    assert len(zones) == 12 and {z.role for z in zones} == {"DI", "DO", "AI", "AO"}
    data["commands"].append(
        dict(
            op="symbols",
            value=dict(
                bindings=[
                    dict(
                        target="device",
                        id="plc",
                        symbol="plc-point",
                        source="example",
                        ports=dict(io="channel0"),
                    )
                ]
            ),
        )
    )
    with pytest.raises(ValueError, match="INCOMPLETE_PLC_SYMBOL"):
        machine(tmp_path / "partial", data)
    assert {z.ports["io"] for z in zones} == {c.port for c in p.channels}
    with pytest.raises(ValueError, match="DEVICE_GLYPH_UNRESOLVED"):
        symbols.device_glyphs("supply")


@pytest.mark.parametrize(
    ("kind", "glyph"),
    [("emergency_stop", "pushbutton-nc"), ("pushbutton", "emergency-stop")],
)
def test_stop_actuator_cannot_be_swapped(tmp_path, kind, glyph):
    data = sample()
    next(
        op
        for op in data["commands"][-1]["value"]["mechanisms"]
        if op["device"] == "stop"
    )["kind"] = kind
    data["commands"].append(
        dict(
            op="symbols",
            value=dict(
                bindings=[
                    dict(
                        target="path",
                        id="off",
                        symbol=glyph,
                        source="example",
                        ports=dict(a="stop-11", b="stop-12"),
                    )
                ]
            ),
        )
    )
    with pytest.raises(ValueError, match="SYMBOL_MECHANISM_MISMATCH"):
        machine(tmp_path, data)


def test_conflicting_protection_graphic_rejected(tmp_path):
    data = sample()
    data["commands"].append(
        dict(
            op="symbols",
            value=dict(
                bindings=[
                    dict(
                        target="path",
                        id="cutout1",
                        symbol="circuit-breaker",
                        source="example",
                        ports=dict(a="cutout-1", b="cutout-2"),
                    )
                ]
            ),
        )
    )
    with pytest.raises(ValueError, match="SYMBOL_MECHANISM_MISMATCH"):
        machine(tmp_path, data)
