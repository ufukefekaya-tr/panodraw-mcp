"""A physical feeder may serve multiple functions across strip and sheet boundaries."""

from pathlib import Path

import pytest
from pypdf import PdfReader
from test_behavior import machine

from panodraw_mcp import plot_audit
from panodraw_mcp.scene import make_scene


def panel(depth, reverse):
    commands = []

    def add(table, key, **row):
        if table != "sources":
            row["source"] = "brief"
        commands.append(dict(op="upsert", table=table, record=dict(id=key, **row)))

    def wire(i, a, b, fn):
        if reverse:
            a, b = b, a
        add("wires", "w" + str(i), a=a, b=b, number=str(i), net="common", function=fn)

    add(
        "sources",
        "brief",
        title="Synthetic example",
        kind="synthetic",
        reference="test",
    )
    add("potentials", "rail", label="DC", role="positive")
    add("nets", "common", potential="rail")
    add("devices", "source", kind="supply", tag="U20", enclosure="a")
    add("ports", "start", device="source", label="+", role="positive")
    cursor = "start"
    for i in range(1, depth + 1):
        slot = str(i)
        name = "pin" + slot
        add("strips", "s" + slot, tag="XT" + slot, enclosure="box" + slot)
        add("devices", name, kind="terminal", tag="T" + slot, enclosure="box" + slot)
        for side in ("in", "out"):
            add("ports", name + side, device=name, label=side, role="positive")
        add(
            "terminals",
            "t" + slot,
            strip="s" + slot,
            position="3",
            inner=name + "in",
            outer=name + "out",
        )
        wire(i, cursor, name + "in", "main")
        cursor = name + "out"
    for i, fn in enumerate(("aux", "main", "signals"), 20):
        add("functions", fn, family=fn, title=fn)
        add("devices", fn, kind="sensor", tag="B" + str(i), enclosure="field")
        add("ports", "p" + fn, device=fn, label="+", role="positive")
        wire(i, cursor, "p" + fn, fn)
    commands.append(dict(op="coupling", value={}))
    return dict(
        create=dict(
            operation="create",
            project_id="taps",
            title="Remote distribution",
            document="EC",
            project_version="v2",
            issue_date="2026-03-03",
        ),
        commands=commands,
    )


@pytest.mark.parametrize(("depth", "reverse"), [(1, False), (2, True), (3, False)])
def test_multi_sheet_terminal_feed(tmp_path, depth, reverse, monkeypatch):
    _, svc = machine(tmp_path, panel(depth, reverse))
    p, h = svc.workspace.read("taps")
    pages = make_scene(p)
    assert len(pages) == 3
    assert sum(s.role == "terminal" for page in pages for s in page.shapes) == depth
    assert sum(t.text.startswith("W /") for page in pages for t in page.labels) == 4
    result = svc.drawing(p.id, "build", "check", h)
    folder = Path(result["project_pdf"]).parent
    data = svc.verify(p.id, "check")["profiles"]["TECHNICAL"]["plot_audit"]
    assert data["terminal_round_trips"] == depth
    assert data["wires"] == depth + 3
    assert len(PdfReader(folder / "TECHNICAL" / "drawing.pdf").pages) == 3
    # Each outlet has a separate destination in the combined terminal plan.
    book = PdfReader(folder / "project.pdf")
    plan = next(
        pg
        for pg in list(book.pages)[3:]
        if pg.extract_text().splitlines()[:2] == ["TERMINAL PLAN", f"box{depth}"]
    )
    targets = {a.get_object()["/Dest"][0].idnum for a in plan["/Annots"]}
    assert targets == {pg.indirect_reference.idnum for pg in list(book.pages)[:3]}
    # Page numbers alone must not validate a continuation to the wrong pin.
    original = plot_audit._read_links

    def moved(*args):
        return [(role, dst, (0, 0)) for role, dst, xy in original(*args)]

    monkeypatch.setattr(plot_audit, "_read_links", moved)
    with pytest.raises(ValueError, match="TERMINAL_CONTINUATION"):
        plot_audit.audit_plots(folder, p)


@pytest.mark.parametrize("reverse", [False, True])
def test_one_dc_output_supplies_multiple_devices(tmp_path, reverse):
    cfg = panel(0, reverse)
    for cmd in cfg["commands"]:
        rec = cmd.get("record", {})
        if rec.get("id") == "source":
            rec["kind"] = "dc_supply"
        if cmd.get("table") == "wires":
            rec["function"] = "main"
    _, svc = machine(tmp_path, cfg)
    p, h = svc.workspace.read("taps")
    (sheet,) = make_scene(p)
    assert sum(s.symbol == "potential-rail" for s in sheet.shapes) == 3
    assert any(t.text == "U20:+" for t in sheet.labels)
    svc.drawing(p.id, "build", "multi", h)
    assert svc.verify(p.id, "multi")["checks"]["plotted_connections"] == "PASS"


@pytest.mark.parametrize(
    ("outer_connected", "mixed"),
    [(False, False), (True, True), (False, True), (True, False)],
)
def test_terminal_ends_on_the_drawing_without_inventing_a_destination(
    tmp_path, outer_connected, mixed
):
    import ezdxf

    cfg = panel(1, outer_connected)
    # One side is explicitly unused. Retain another device on a separate
    # branch in the mixed case to exercise both planning paths.
    commands = []
    for command in cfg["commands"]:
        table = command.get("table")
        record = command.get("record", {})
        if (
            table == "devices"
            and record["kind"] == "sensor"
            and (not mixed or record["id"] != "main")
        ):
            continue
        if (
            table == "ports"
            and record["device"] in {"signals", "aux", "main"}
            and (not mixed or record["device"] != "main")
        ):
            continue
        if table == "wires":
            if record["id"] == "w1":
                if outer_connected:
                    record["a"] = "pin1out"
            elif mixed and record["id"] == "w21":
                record.update(a="start", b="pmain", function="main")
            else:
                continue
        commands.append(command)
    cfg["commands"] = commands
    _, svc = machine(tmp_path, cfg)
    p, h = svc.workspace.read("taps")
    result = svc.drawing("taps", "build", "single", h)
    assert result["terminal_plan"]["open_inner"] == int(outer_connected)
    assert result["terminal_plan"]["open_outer"] == int(not outer_connected)
    folder = Path(result["project_pdf"]).parent
    audit = svc.verify("taps", "single")["profiles"]["TECHNICAL"]["plot_audit"]
    assert audit["terminal_round_trips"] == 1 and audit["wires"] == 1 + mixed
    assert (
        "OPEN" in PdfReader(folder / "lists/terminal-plan.pdf").pages[0].extract_text()
    )
    assert "OPEN" in PdfReader(folder / "TECHNICAL/drawing.pdf").pages[0].extract_text()
    row = svc.reports("taps", "terminals")["rows"][0]
    empty = "inner" if outer_connected else "outer"
    assert not row[empty + "_id"] and not row[empty + "_target"]
    # Removing just the side marker must invalidate the independent plot audit.
    dxf = folder / "TECHNICAL/sheet-0001.dxf"
    doc = ezdxf.readfile(dxf)
    space = doc.modelspace()
    (marker,) = [t for t in space.query("TEXT") if t.dxf.text == "OPEN"]
    space.delete_entity(marker)
    doc.saveas(dxf)
    with pytest.raises(ValueError, match="TERMINAL_OPEN_MARK"):
        plot_audit.audit_plots(folder, p)


def test_terminal_on_another_function_is_not_an_open_side():
    from types import SimpleNamespace as Item

    from panodraw_mcp.flow import lanes

    left = Item(a="p", b="inner")
    right = Item(a="outer", b="q")
    project = Item(
        ports=[],
        devices=[],
        wires=[left, right],
        device_paths=[],
        terminals=[Item(id="t", strip="strip", inner="inner", outer="outer")],
    )
    with pytest.raises(ValueError, match="FLOW_OPEN_COMPONENT"):
        list(lanes(project, [left]))


@pytest.mark.parametrize("spacing", [9, 55])
def test_shared_destination_prints_unique_port_names(tmp_path, spacing):
    from panodraw_mcp.flow import Flow
    from panodraw_mcp.scene import Page
    from panodraw_mcp.typography import TECHNICAL_FONT, drawing_font

    _, svc = machine(tmp_path, panel(2, False))
    model, _ = svc.workspace.read("taps")
    f = Flow(model)
    f.pages = [Page(i, "power", "Test", 420, 297, composed=True) for i in (1, 2)]
    # Both ports have the same local label, but belong to different devices.
    for i in (1, 2):
        x = 128 + i * spacing
        f.source_refs[f"pin{i}in"] = [(1, x, 120), (2, x, 120)]
    with drawing_font(TECHNICAL_FONT):
        f.wire_references()
    for page in f.pages:
        names = [lab.text for lab in page.labels]
        assert len(set(names)) == 2
        assert len({s.split()[1] for s in names}) == (1 if spacing == 9 else 2)
        assert {s.split()[2] for s in names} == {"T1:in", "T2:in"}
    with pytest.raises(ValueError, match="AMBIGUOUS_XREF"):
        plot_audit._read_links(None, {}, None, {"W /2.C2": [(11, 20), (10, 20)]}, None)


def test_schedule_wrap_prefers_words_and_keeps_identifier_characters():
    from panodraw_mcp.schedules import _wrap
    from panodraw_mcp.typography import TECHNICAL_FONT, drawing_font, text_width

    with drawing_font(TECHNICAL_FONT):
        width = text_width("operating stat", 2.5)
        assert list(_wrap("operating status", width)) == ["operating", "status"]
        tag = "FIELD_UNIT_XTPOWER-0293"
        lines = list(_wrap(tag, width))
        assert len(lines) > 1 and "".join(lines) == tag
