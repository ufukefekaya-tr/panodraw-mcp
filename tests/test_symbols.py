"""Exercise source-bound catalog geometry and actual CAD/PDF readback."""

from pathlib import Path

import ezdxf
import pytest

from panodraw_mcp.cli import invoke
from panodraw_mcp.output import inspect_dxf, inspect_pdf, make_dxf, make_pdf
from panodraw_mcp.scene import Page, make_scene
from panodraw_mcp.service import Panodraw
from panodraw_mcp.store import Workspace, json_bytes
from panodraw_mcp.symbols import SymbolLibrary, across, builtin_library, builtin_symbols

SELECTION = "qa-distinct-contact"


def test_catalog_uses_one_body_across_contact_spacings():
    symbol = builtin_symbols()["circuit-breaker"]
    sig = set()
    for span in [10, 12, 14, 19]:
        path = across(symbol, (25, 55), (25 + span, 55))
        sig.add(tuple(path.parts[: len(symbol.geometry)]))
        first, second = path.parts[-2:]
        assert path.xy(first.a) == (25, 55)
        assert path.xy(second.b) == (25 + span, 55)
    assert len(sig) == 1
    with pytest.raises(ValueError, match="SYMBOL_REQUIRES_PORT_SPACING"):
        across(symbol, (25, 55), (30, 55))


def test_native_curves_closed_polyline_and_rotation_readback(tmp_path):
    page = Page(1, "qa", "Symbols", 297, 210)
    library = builtin_symbols()
    for i, angle in enumerate([0, 90, 180, 270]):
        for k, name in enumerate(["transformer", "motor", "braking-resistor"]):
            page.shapes.append(
                library[name].placed(30 + i * 35, 90 + k * 25, rotation=angle)
            )
    pdf, dxf = tmp_path / "proof.pdf", tmp_path / "proof.dxf"
    make_pdf(pdf, [page])
    make_dxf(dxf, page)
    inspect_pdf(pdf, [page])
    inspect_dxf(dxf, page)
    doc = ezdxf.readfile(dxf)
    assert len(doc.modelspace().query("INSERT")) == 12
    children = [
        child for block in doc.blocks if block.name.startswith("PD_") for child in block
    ]
    assert {"ARC", "CIRCLE", "LWPOLYLINE"} <= {e.dxftype() for e in children}
    assert any(e.dxftype() == "LWPOLYLINE" and e.closed for e in children)
    assert not doc.audit().errors


@pytest.mark.parametrize(
    ("mutation", "code"),
    [
        ("white", "DXF_SYMBOL_BLOCK_HIDDEN"),
        ("width", "DXF_SYMBOL_BLOCK_POLYLINE_STYLE"),
        ("units", "DXF_SYMBOL_UNITS_MISMATCH"),
        ("stretch", "DXF_SYMBOL_INSERT_MISMATCH"),
        ("dashes", "DXF_MECHANICAL_LINESTYLE_MISMATCH"),
    ],
)
def test_native_symbol_geometry_and_pen_tampering(tmp_path, mutation, code):
    dxf = tmp_path / "proof.dxf"
    page = Page(1, "qa", "Symbols", 297, 210)
    page.shapes.append(builtin_symbols()["dc-supply"].placed(60, 90))
    make_dxf(dxf, page)
    doc = ezdxf.readfile(dxf)
    ref = doc.modelspace().query("INSERT")[0]
    child = doc.blocks.get(ref.dxf.name).query("LWPOLYLINE")[0]
    if mutation == "white":
        child.rgb = (255, 255, 255)
    elif mutation == "width":
        child.dxf.const_width = 15
    elif mutation == "units":
        doc.units = 1
    elif mutation == "stretch":
        ref.dxf.xscale = 2
    else:
        doc.header["$LTSCALE"] = 50
    doc.saveas(dxf)
    with pytest.raises(ValueError, match=code):
        inspect_dxf(dxf, page)


def project_with_composed_pair(tmp_path):
    service = Panodraw(Workspace(tmp_path))

    def call(tool, **kwargs):
        return invoke(
            service, tool, json_bytes({"project_id": "symbol-case", **kwargs})
        )

    created = call(
        "project",
        operation="create",
        title="Symbol test",
        document="SYM-01",
        project_version="v2",
    )
    commands = []

    def record(table, **values):
        if table != "sources":
            values.setdefault("source", "decision")
        commands.append(dict(op="upsert", table=table, record=values))

    record(
        "sources",
        id="decision",
        kind="user_decision",
        title="Project definition",
        reference="Independent synthetic fixture",
    )
    record(
        "sources",
        id="calc",
        kind="calculator",
        title="Voltage estimate",
        reference="Numeric estimate only",
    )
    for device, kind, tag in (("left", "plc", "A1"), ("right", "drive", "U1")):
        record("devices", id=device, tag=tag, kind=kind, enclosure="panel")
    record("functions", id="controls", family="controls", title="Control connection")
    for i in (1, 2):
        a, b = f"a{i}", f"b{i}"
        record("ports", id=a, device="left", label=str(i))
        record("ports", id=b, device="right", label=str(i))
        record("potentials", id=f"pot{i}", label=f"Signal {i}", role="signal")
        record("nets", id=f"net{i}", potential=f"pot{i}")
        record(
            "wires",
            id=f"wire{i}",
            net=f"net{i}",
            a=a,
            b=b,
            function="controls",
            number=str(i),
        )
    record(
        "diagrams",
        id="paired",
        kind="device_pair",
        title="Composed pair",
        left_ports=["a1", "a2"],
        right_ports=["b1", "b2"],
        right_kind="network",
    )
    state = call("design", expected_sha256=created["model_sha256"], commands=commands)
    return service, call, state["model_sha256"]


@pytest.mark.parametrize(
    "license_expression", ["MIT", "Apache-2.0", "LicenseRef-Local"]
)
def test_external_definition_flows_from_revision_to_composed_dxf(
    tmp_path, license_expression
):
    service, call, sha = project_with_composed_pair(tmp_path)
    definition = {
        "id": "qa-library",
        "release": "1.0.1",
        "author": "Fixture author",
        "license": license_expression,
        "reference": "../fixture-reference.json",
        "symbols": [
            {
                "id": SELECTION,
                "title": "Two-pin signal element",
                "family": "drive",
                "device_kinds": ["drive"],
                "pins": [
                    {"id": "top", "at": [0, 2], "roles": ["signal"]},
                    {"id": "bottom", "at": [0, -2], "roles": ["signal"]},
                ],
                "geometry": [
                    {"kind": "line", "a": [0, 2], "b": [5, 2]},
                    {"kind": "line", "a": [0, -2], "b": [5, -2]},
                    {
                        "kind": "polyline",
                        "points": [[5, 2], [8, 0], [5, -2]],
                        "closed": True,
                    },
                ],
            }
        ],
    }
    ext = SymbolLibrary.model_validate_json(json_bytes(definition))
    binding = dict(
        target="device",
        id="right",
        symbol=SELECTION,
        source="calc",
        ports={"top": "b1", "bottom": "b2"},
    )
    command = dict(
        op="symbols",
        value=dict(
            external=definition,
            external_sha256=ext.digest(),
            bindings=[binding],
        ),
    )
    external = command["value"]
    with pytest.raises(ValueError, match="SYMBOL_LIBRARY_INVALID_SPDX_EXPRESSION"):
        call(
            "design",
            expected_sha256=sha,
            commands=[
                dict(
                    command,
                    value=dict(
                        external,
                        external=dict(definition, license="unknown no permission"),
                    ),
                )
            ],
        )
    with pytest.raises(ValueError, match=r"external.path"):
        call(
            "design",
            expected_sha256=sha,
            commands=[
                dict(
                    command,
                    value=dict(
                        external,
                        external=dict(definition, path="../fixture-reference.json"),
                    ),
                )
            ],
        )
    with pytest.raises(ValueError, match="SYMBOL_BINDING_NEEDS_DEVICE_EVIDENCE"):
        call("design", expected_sha256=sha, commands=[command])
    assert service.workspace.read("symbol-case")[1] == sha
    binding["source"] = "decision"
    edited = call("design", expected_sha256=sha, commands=[command])
    project, _ = service.workspace.read("symbol-case")
    (page,) = make_scene(project)
    (placed,) = [shape for shape in page.shapes if shape.symbol == SELECTION]
    assert placed.identity == "right"
    assert set(placed.xy(pin.at) for pin in ext.symbols[0].pins) <= set(page.marks)
    catalog = call("catalog", include_geometry=True, query=SELECTION)
    entry = catalog["symbol_libraries"][1]
    assert entry["sha256"] == ext.digest()
    assert entry["license"] == license_expression
    assert entry["qualification"] == "DECLARED_UNVERIFIED"
    response = call(
        "drawing",
        operation="build",
        build_id="qualified-artifact",
        expected_sha256=edited["model_sha256"],
    )
    doc = ezdxf.readfile(Path(response["path"]) / "TECHNICAL/sheet-0001.dxf")
    assert any(
        e.get_xdata("PANODRAW_SYMBOL")[0].value == SELECTION
        for e in doc.modelspace().query("INSERT")
    )
    assert call("verify", build_id="qualified-artifact")["status"] == "PASS"


def test_library_declares_reviewer_scope():
    library = builtin_library()
    assert len({s.family for s in library.symbols}) >= 25
    assert all(symbol.references for symbol in library.symbols)


@pytest.mark.parametrize(
    ("table", "record"),
    [
        (
            "potentials",
            {
                "id": "pot1",
                "label": "+24 VDC",
                "role": "positive",
                "voltage_v": 48,
                "current_type": "dc",
                "source": "decision",
            },
        ),
        (
            "potentials",
            {
                "id": "pot1",
                "label": "48V AC",
                "role": "positive",
                "voltage_v": 48,
                "current_type": "dc",
                "source": "decision",
            },
        ),
    ],
)
def test_contradictory_voltage_caption_does_not_enter_the_revision(
    tmp_path, table, record
):
    service, call, sha = project_with_composed_pair(tmp_path)
    with pytest.raises(ValueError, match="VOLTAGE_CAPTION_CONFLICT"):
        call(
            "design",
            expected_sha256=sha,
            commands=[
                {
                    "op": "upsert",
                    "table": table,
                    "record": record,
                }
            ],
        )
    assert service.workspace.read("symbol-case")[1] == sha
