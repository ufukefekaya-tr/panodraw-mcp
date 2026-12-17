"""A mixed installation is compiled from ordinary records without page recipes."""

import json
import runpy
from pathlib import Path

import pytest
from test_behavior import machine

from panodraw_mcp.output import inspect_layout, list_rows
from panodraw_mcp.scene import make_scene


@pytest.fixture(scope="module")
def installation(tmp_path_factory):
    build = runpy.run_path(
        str(Path(__file__).parents[1] / "examples" / "vacuum" / "generate.py")
    )
    cfg = build["finish"]()
    pid = cfg["create"]["project_id"]
    _, svc = machine(tmp_path_factory.mktemp("vacuum"), cfg)
    svc.numbering(pid, svc.workspace.read(pid)[1])
    project, sha = svc.workspace.read(pid)
    return svc, project, sha


def test_same_row_coil_and_contact_are_distinct(installation):
    _, model, _ = installation
    assert not model.diagrams
    pages = make_scene(model)
    inspect_layout(pages)
    points = {
        (s.identity, s.role): (pg.ordinal, s.origin) for pg in pages for s in pg.shapes
    }
    coil = points["KM1-coil", "coil"]
    aux = points["KM1-aux", "normally_open"]
    edges = {
        ((pg.ordinal, t.reference_xy), (t.target_page, t.target_xy))
        for pg in pages
        for t in pg.labels
        if t.target_page
    }
    assert coil[0] == aux[0] and coil[1][1] == aux[1][1] and coil != aux
    assert (coil, aux) in edges and (aux, coil) in edges
    assert all(a != b and (b, a) in edges for a, b in edges)
    for owner in ("VFD1", "PC1", "SD1", "RIO1", "PLC"):
        seen = {
            pg.ordinal
            for pg in pages
            for s in pg.shapes
            if s.identity == owner and s.symbol == "port-bank"
        }
        assert len(seen) > 1
        for n in seen:
            assert any(
                t.target_page in seen - {n} and t.text.startswith("D /")
                for t in pages[n - 1].labels
            )
    assert sum(s.role == "motor" for pg in pages for s in pg.shapes) == 3
    assert sum(s.kind == "link" for pg in pages for s in pg.strokes) == 5
    assert sum(s.kind == "wire" for pg in pages for s in pg.strokes) == 174
    for pg in pages:
        for stroke in pg.strokes:
            if stroke.start in {
                "RIO1-AO01",
                "PLC-AO01",
                "RIO1-DO02",
                "G1-p24V",
                "NET-L1",
            }:
                assert stroke.a[1] > stroke.b[1]


@pytest.mark.parametrize("paper", ["A0", "A1", "A2", "A3", "A4"])
def test_shared_feeds_are_physically_drawn_on_mixed_pages(installation, paper):
    _, model, _ = installation
    p = model.model_copy(
        update={"profile": model.profile.model_copy(update={"paper": paper})}
    )
    pages = make_scene(p)
    inspect_layout(pages)
    observed = set()
    for page in pages:
        connections = {}
        for wire in page.strokes:
            if wire.kind == "wire":
                for key, xy in ((wire.start, wire.a), (wire.end, wire.b)):
                    connections.setdefault(key, set()).add(xy)
        for pin, tips in connections.items():
            if len(tips) < 2:
                continue
            rails = sorted(
                (
                    s
                    for s in page.shapes
                    if s.symbol == "potential-rail" and s.identity == pin
                ),
                key=lambda s: s.origin,
            )
            assert {s.xy(s.parts[-1].b) for s in rails} == tips
            for a, b in zip(rails, rails[1:], strict=False):
                assert a.xy(a.parts[0].b) == b.xy(b.parts[0].a)
            assert all(s.xy(s.parts[-1].a) in page.junctions for s in rails)
            observed.add(pin)
    assert {"B1-PE", "D1-p24V", "D2-0V"} <= observed


@pytest.mark.parametrize("reverse", [False, True])
def test_two_motor_feeds_use_one_input_terminal_per_pole(tmp_path, reverse):
    from test_flow import build_input

    cfg = build_input(2)
    changes = []
    keys = {f"x0{pin}" for pin in ("1", "2", "3", "PE")}
    for cmd in cfg["commands"]:
        record = cmd.get("record", {})
        if cmd.get("table") == "wires":
            if record["id"].startswith("g1incoming"):
                continue
            if record["a"].removeprefix("g1").removesuffix("-in") in keys:
                record["a"] = record["a"].removeprefix("g1")
            if reverse:
                record["a"], record["b"] = record["b"], record["a"]
        elif record.get("id", "").removeprefix("g1").split("-")[0] in keys and record[
            "id"
        ].startswith("g1"):
            continue
        changes.append(cmd)
    cfg["commands"] = changes
    _, svc = machine(tmp_path, cfg)
    pid = cfg["create"]["project_id"]
    svc.numbering(pid, svc.workspace.read(pid)[1])
    m, h = svc.workspace.read(pid)
    pages = make_scene(m)
    inspect_layout(pages)
    for key in keys:
        terminals = [
            s
            for pg in pages
            for s in pg.shapes
            if s.role == "terminal" and s.identity == key
        ]
        taps = [
            s
            for pg in pages
            for s in pg.shapes
            if s.symbol == "potential-rail" and s.identity == key + "-in"
        ]
        assert len(terminals) == 1 and len(taps) == 2
        junction = taps[0].xy(taps[0].parts[0].a)
        assert any(junction in line for line in terminals[0].bounds_for_layout())
        assert taps[0].xy(taps[0].parts[0].b) == taps[1].xy(taps[1].parts[0].a)
        line = next(t for t in list_rows(m)["terminals"] if t["id"] == key)
        assert len(set(line["inner_number"].split(" | "))) == 2
    assert (
        sum(s.kind == "wire" for pg in pages for s in pg.strokes) == len(m.wires) == 58
    )
    svc.drawing(pid, "build", "two", h)
    assert svc.verify(pid, "two")["status"] == "PASS"


def test_adjacent_motor_pin_caption_stays_inside_its_bank(installation):
    _, model, _ = installation
    from panodraw_mcp.assemblies import MachinePages
    from panodraw_mcp.flow import Flow
    from panodraw_mcp.scene import Page
    from panodraw_mcp.typography import TECHNICAL_FONT, drawing_font

    f = Flow(model)
    with drawing_font(TECHNICAL_FONT):
        f.plan_rails([])
        bank = MachinePages(f, {})
        line = next(
            pin.id for pin in model.ports if pin.device != "B1" and pin.role == "line"
        )
        earth = next(
            pin for pin in model.ports if pin.device == "B1" and pin.role == "pe"
        )
        f.ports[earth.id] = earth.model_copy(update={"label": "P17.PE"})
        page = Page(1, "test", "Wiring", 420, 297, composed=True)
        bank.blocks(page, [(line, 68), (earth.id, 80)], 233, 1)
        inspect_layout([page])
        t = next(t for t in page.labels if t.text == "P17.PE")
        assert 75 < t.x and t.x + t.width < 91


@pytest.mark.parametrize("paper", ["A3", "A2", "A0"])
def test_repeated_poles_keep_printed_links_on_their_own_lead(installation, paper):
    from panodraw_mcp.typography import drawing_font, text_width

    _, model, _ = installation
    profile = model.profile.model_copy(update={"paper": paper, "column_origin": 0})
    pages = make_scene(model.model_copy(update={"profile": profile}))
    inspect_layout(pages)
    tested = set()
    for page in pages:
        if not any(s.role == "motor" for s in page.shapes):
            continue
        for t in page.labels:
            if not t.text.startswith("W /"):
                continue
            x, y = t.reference_xy
            wire = next(
                (s for s in page.strokes if s.a == (x, y) or s.b == (x, y)), None
            )
            if not wire or not {wire.start, wire.end} & {
                "B1-L1",
                "B1-L2",
                "B1-L3",
                "B1-PE",
            }:
                continue
            if not any(s.a[1] == y and s.start == "B1-L2" for s in page.strokes):
                continue
            with drawing_font(page.font):
                left, bottom, right, top = t.bounds(text_width(t.text, t.size))
            assert 0 < left - x <= 2 and top < y
            assert all(
                not (
                    x < s.a[0] < right
                    and s.a[0] == s.b[0]
                    and min(s.a[1], s.b[1]) < top
                    and max(s.a[1], s.b[1]) > bottom
                )
                for s in page.strokes
                if s.kind == "wire"
            )
            port = wire.start if wire.a == (x, y) else wire.end
            name = port.removeprefix("B1-")
            if len(t.text.split()) > 2:
                assert t.text.split()[-1] == name
            tested.add(name)
    assert tested == {"L1", "L2", "L3", "PE"}


@pytest.mark.parametrize(
    "name", ["motor-1ph", "motor-1ph-pe", "motor-3ph", "motor-3ph-pe"]
)
def test_motor_pitch_changes_lead_ins_only(name):
    from panodraw_mcp.assemblies import spread_motor
    from panodraw_mcp.symbols import DeviceGlyph, builtin_symbols

    stock = builtin_symbols()[name]
    before = stock.model_dump()
    glyph = DeviceGlyph(stock, {p.id: p.id for p in stock.pins}, "motor")
    placed = spread_motor(glyph, 26)
    assert placed.ports == glyph.ports
    assert [p.id for p in placed.symbol.pins] == list(glyph.ports)
    assert (
        placed.symbol.geometry[: -len(stock.pins)] == stock.geometry[: -len(stock.pins)]
    )
    assert stock.model_dump() == before
    for a, b in zip(placed.symbol.pins, placed.symbol.pins[1:], strict=False):
        assert b.at[0] - a.at[0] == 26
    custom = DeviceGlyph(
        stock.model_copy(update={"id": "field-motor"}), glyph.ports, "motor"
    )
    assert spread_motor(custom, 26) is custom


def test_short_paper_splits_deep_feed_from_unrelated_loads(tmp_path):
    from test_distribution import panel

    cfg = panel(2, False)
    cfg["create"]["profile"] = {"paper": "A4"}

    # A second independent source and a through terminal in the feed function.
    def add(table, key, **fields):
        cfg["commands"].insert(
            -1,
            dict(
                op="upsert", table=table, record=dict(id=key, source="brief", **fields)
            ),
        )

    add("potentials", "other-p", label="Other", role="positive")
    add("nets", "other", potential="other-p")
    add("devices", "feed-b", kind="supply", tag="U2", enclosure="b")
    add("devices", "load-b", kind="sensor", tag="B6", enclosure="b")
    add("devices", "tx", kind="terminal", tag="T9", enclosure="box1")
    for owner, name in [
        ("feed-b", "bus"),
        ("load-b", "load"),
        ("tx", "in"),
        ("tx", "out"),
    ]:
        add("ports", name, device=owner, label=name, role="positive")
    add("terminals", "through", strip="s1", position="4", inner="in", outer="out")
    for n, a, b in [("65", "bus", "in"), ("66", "out", "load")]:
        add("wires", "w" + n, a=a, b=b, net="other", number=n, function="main")
    _, svc = machine(tmp_path, cfg)
    model, sha = svc.workspace.read("taps")
    pages = make_scene(model)
    inspect_layout(pages)
    assert len([p for p in pages if p.family == "main"]) == 2
    svc.drawing(model.id, "build", "compact", sha)
    assert svc.verify(model.id, "compact")["status"] == "PASS"


@pytest.mark.parametrize("direction", ["AI", "AO", "DI", "DO"])
def test_channel_number_is_not_inferred_from_its_pin(installation, direction):
    _, model, _ = installation
    ch = next(c for c in model.channels if c.direction == direction)
    copy = model.model_copy(
        update={
            "ports": [
                p.model_copy(update={"label": "4"}) if p.id == ch.port else p
                for p in model.ports
            ],
            "channels": [
                c.model_copy(update={"id": direction + "7"}) if c == ch else c
                for c in model.channels
            ],
        }
    )
    pages = make_scene(copy)
    inspect_layout(pages)
    labels = {label.text for pg in pages for label in pg.labels}
    assert (
        direction + "7" in labels and "4" in labels and direction + " 4" not in labels
    )


def test_project_pdf_same_tag_in_two_enclosures(installation, tmp_path):
    from panodraw_mcp.output import make_pdf
    from panodraw_mcp.plot_audit import _audit_navigation
    from panodraw_mcp.schedules import project_pages, schedules

    _, original, _ = installation
    model = original.model_copy(
        update={
            "strips": [
                s.model_copy(update={"tag": "X1"}) if s.id == "X4" else s
                for s in original.strips
            ]
        }
    )
    sheets = make_scene(model)
    lists = schedules(model, sheets, list_rows(model))
    (tmp_path / "lists").mkdir()
    make_pdf(tmp_path / "lists/terminal-plan.pdf", lists["terminal-plan"])
    make_pdf(tmp_path / "project.pdf", project_pages(sheets, lists))
    touches = {
        s.identity: (pg.ordinal, s.origin)
        for pg in sheets
        for s in pg.shapes
        if s.role == "terminal"
    }
    strips = {s.id: s for s in model.strips}
    assert (
        strips["X1"].tag == strips["X4"].tag
        and strips["X1"].enclosure != strips["X4"].enclosure
    )
    assert (
        _audit_navigation(tmp_path, len(sheets), model.terminals, touches, strips) == 50
    )
    bad = {**strips, "X4": strips["X1"]}
    with pytest.raises(ValueError, match="BOOK_ENCLOSURE"):
        _audit_navigation(tmp_path, len(sheets), model.terminals, touches, bad)


def test_native_terminal_schedule_and_readback(installation):
    svc, model, sha = installation
    rows = list_rows(model)
    assert len(rows["terminals"]) == 50 and len(rows["io"]) == 14
    by_wire = {w["id"]: w for w in rows["wires"]}
    for t in rows["terminals"]:
        for side in ("inner", "outer"):
            w = by_wire[t[side + "_id"]]
            assert t[side] in (w["a"], w["b"])
            assert t[side + "_number"] == w["number"]
            assert (
                t[side + "_target"] == w["to_tag" if t[side] == w["a"] else "from_tag"]
            )
    out = svc.drawing(
        model.id, operation="build", expected_sha256=sha, build_id="machine"
    )
    info = svc.drawing(model.id)["terminal_plan"]
    assert (
        info
        == out["terminal_plan"]
        == {
            "strips": 15,
            "terminals": 50,
            "open_inner": 0,
            "open_outer": 0,
            "pdf": "lists/terminal-plan.pdf",
            "table": "lists/terminals.csv",
        }
    )
    folder = Path(out["path"])
    assert Path(out["project_pdf"]) == folder / "project.pdf"
    assert out["profiles"]["TECHNICAL"]["plot_audit"]["terminal_round_trips"] == 50
    assert (folder / info["pdf"]).is_file() and (folder / info["table"]).is_file()
    assert svc.verify(model.id, "machine")["status"] == "PASS"
    assert (folder / "lists/terminal-plan.pdf").exists()
    assert len(list((folder / "lists").glob("terminal-plan-*.dxf"))) >= 2
    assert (folder / "lists/schedules.pdf").exists()
    assert (
        json.loads((folder / "lists/terminals.json").read_bytes()) == rows["terminals"]
    )
    path = folder / "lists/terminal-plan.pdf"
    path.write_bytes((folder / "lists/schedules.pdf").read_bytes())
    import hashlib

    manifest = json.loads((folder / "manifest.json").read_bytes())
    manifest["artifacts"]["lists/terminal-plan.pdf"] = hashlib.sha256(
        path.read_bytes()
    ).hexdigest()
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf8")
    with pytest.raises(ValueError, match="PDF_RECOMPILED_BYTES_MISMATCH"):
        svc.verify(model.id, "machine")
