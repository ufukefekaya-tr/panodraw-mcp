"""Binding parity at real device paths, including an external family."""

import pytest
from test_behavior import machine, sample
from test_machine_pages import installation as installation

from panodraw_mcp.integrity import require_integrity
from panodraw_mcp.output import inspect_layout
from panodraw_mcp.project_codec import decode_project
from panodraw_mcp.scene import make_scene
from panodraw_mcp.store import json_bytes
from panodraw_mcp.symbols import Symbols, builtin_library, path_variants


def test_one_operator_per_contactor_bank(installation):
    _, model, _ = installation
    poles = next(m.main for m in model.coupling.mechanisms if m.device == "KM1")
    occurrences = [
        s for page in make_scene(model) for s in page.shapes if s.identity in poles
    ]
    mirrors = [s for s in occurrences if s.role == "contact-image"]
    assert sorted(s.identity for s in mirrors) == sorted(poles)
    shapes = [s for s in occurrences if s.role != "contact-image"]
    glyph = Symbols(model).definitions["contactor"]
    assert len(shapes) == len(poles) == 3
    assert all(s.parts[: len(glyph.geometry)] == glyph.geometry for s in shapes)
    assert glyph.operator and sum(glyph.operator[-1] in s.parts for s in shapes) == 1


def selected(model, key, symbol, *, target="path", external=None, swap=False):
    path = next(p for p in model.device_paths if p.id == key)
    a, b = (path.b, path.a) if swap else (path.a, path.b)
    owner = next(p.device for p in model.ports if p.id == path.a)
    data = model.model_dump(mode="json")
    data["symbols"] = dict(
        bindings=[
            dict(
                target=target,
                id=key if target == "path" else owner,
                symbol=symbol,
                source=path.source,
                ports=dict(a=a, b=b),
            )
        ]
    )
    if external:
        data["symbols"].update(
            external=external.model_dump(mode="json"), external_sha256=external.digest()
        )
    candidate = decode_project(json_bytes(data))
    require_integrity(candidate)
    return candidate


def test_explicit_path_and_default_are_identical(installation):
    symbol = "solenoid"
    _, model, _ = installation
    bound = selected(model, "YV1-coil", symbol)
    assert bound.symbols.bindings[0].symbol == symbol
    default = make_scene(model)
    assert make_scene(bound) == default
    assert {
        s.identity: s.symbol
        for page in default
        for s in page.shapes
        if s.role == "coil"
    } == {
        "YV1-coil": "solenoid",
        "K1-coil": "relay-coil",
        "KM1-coil": "relay-coil",
    }


def test_discoverable_winding_shares_only_the_device_artwork(installation):
    service, _, _ = installation
    catalog = service.catalog(query="solenoid", include_geometry=True)
    (winding,) = catalog["path_variants"]
    device = next(
        s for s in catalog["symbol_libraries"][0]["symbols"] if s["id"] == winding["id"]
    )
    assert device["device_kinds"] == ["load"] and not device["path_kinds"]
    assert winding["path_kinds"] == ["coil"] and not winding["device_kinds"]
    assert device["geometry"] == winding["geometry"]
    assert all(not {"pe", "data"}.intersection(p["roles"]) for p in winding["pins"])
    assert "geometry" not in service.catalog("solenoid")["path_variants"][0]
    assert not service.catalog("transformer")["path_variants"]


def test_undeclared_mechanism_cannot_be_inferred_from_selection(installation):
    _, model, _ = installation
    unknown = model.model_copy(update={"coupling": None})
    with pytest.raises(ValueError, match="SYMBOL_MECHANISM_MISMATCH"):
        selected(unknown, "YV1-coil", "solenoid")
    with pytest.raises(ValueError, match="SYMBOL_MECHANISM_MISMATCH"):
        selected(unknown, "YV1-coil", "solenoid-valve")


def test_valve_requires_declaration_and_keeps_conductors(installation):
    _, generic, _ = installation
    data = generic.model_dump(mode="json")
    op = next(m for m in data["coupling"]["mechanisms"] if m["kind"] == "solenoid")
    op["kind"] = "solenoid_valve"
    valve = decode_project(json_bytes(data))
    require_integrity(valve)
    declared = make_scene(valve)
    inspect_layout(declared)
    assert declared == make_scene(selected(valve, op["coil"], "solenoid-valve"))
    assert [p.strokes for p in declared] == [p.strokes for p in make_scene(generic)]
    assert [
        s.symbol
        for page in declared
        for s in page.shapes
        if s.identity == op["coil"] and s.role == "coil"
    ] == ["solenoid-valve"]
    with pytest.raises(ValueError, match="SYMBOL_MECHANISM_MISMATCH"):
        selected(valve, op["coil"], "solenoid")
    with pytest.raises(ValueError, match="SYMBOL_PATH_ENDPOINT_MISMATCH"):
        selected(valve, op["coil"], "solenoid-valve", swap=True)


def test_device_and_old_custom_path_remain_distinct(installation):
    _, model, _ = installation
    device = selected(model, "YV1-coil", "solenoid", target="device")
    assert Symbols(device).bindings["device", "YV1"].symbol == "solenoid"
    custom = path_variants()["solenoid"].model_copy(
        update={"id": "solenoid-coil", "family": "solenoid"}
    )
    lib = builtin_library().model_copy(update={"id": "field", "symbols": (custom,)})
    external = selected(model, "YV1-coil", "solenoid-coil", external=lib)
    path = next(p for p in external.device_paths if p.id == "YV1-coil")
    assert Symbols(external).path(path) == custom
    with pytest.raises(ValueError, match="SYMBOL_MECHANISM_MISMATCH"):
        selected(model, "K1-coil", "solenoid-coil", external=lib)


@pytest.mark.parametrize(
    ("key", "symbol"),
    [
        ("K1-coil", "solenoid"),
        ("K1-coil", "solenoid-valve"),
        ("YV1-coil", "solenoid-valve"),
        ("KM1-coil", "solenoid"),
        ("YV1-coil", "relay-coil"),
        ("QF1-1", "fuse"),
        ("QF1-1", "motor-protection"),
        ("KM1-aux", "contactor"),
        ("KM1-1", "no-contact"),
    ],
)
def test_role_swaps_fail(installation, key, symbol):
    with pytest.raises(ValueError, match="SYMBOL_MECHANISM_MISMATCH"):
        selected(installation[1], key, symbol)


def test_swapped_actuator_ports_fail(installation):
    with pytest.raises(ValueError, match="SYMBOL_PATH_ENDPOINT_MISMATCH"):
        selected(installation[1], "YV1-coil", "solenoid", swap=True)


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        ("fuse", "fuse"),
        ("breaker", "circuit-breaker"),
        ("motor_protection", "motor-protection"),
    ],
)
def test_same_feeder_routes_by_mechanism(tmp_path, kind, expected):
    config = sample()
    mechanisms = config["commands"][-1]["value"]["mechanisms"]
    next(m for m in mechanisms if m["kind"] == "fuse")["kind"] = kind
    _, svc = machine(tmp_path, config)
    model, _ = svc.workspace.read(config["create"]["project_id"])
    pages = make_scene(model)
    inspect_layout(pages)
    assert [
        s.symbol
        for page in pages
        for s in page.shapes
        if s.identity in {"cutout1", "cutout2", "cutout3"}
    ] == [expected] * 3
