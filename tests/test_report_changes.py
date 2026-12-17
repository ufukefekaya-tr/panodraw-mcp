"""Seven report views have their own, revision-aware identities."""

import json

import pytest
from pypdf import PdfReader
from test_automation_group import create, example, extension, send
from test_behavior import machine
from test_distribution import panel

from panodraw_mcp.cli import invoke
from panodraw_mcp.engineering import check
from panodraw_mcp.output import list_rows, write_lists
from panodraw_mcp.scene import make_scene
from panodraw_mcp.schedules import schedules
from panodraw_mcp.service import Panodraw
from panodraw_mcp.store import Workspace, json_bytes


@pytest.mark.parametrize(
    "mode",
    [
        "separate",
        "bypass",
        "via_strip",
        "proposed",
        "same_id",
        "missing",
        "jumper",
        "jumper_same_id",
        "jumper_reversed",
    ],
)
def test_trace_io_to_declared_terminal(tmp_path, mode):
    cfg = panel(2, False)
    commands = []
    for command in cfg["commands"]:
        if command["op"] != "upsert":
            continue
        row = command["record"]
        if row["id"] == "source":
            row["kind"] = "plc"
        if row["id"] in {"w21", "w22"}:
            continue
        if row["id"] == "w2":
            if mode == "separate":
                continue
            if mode == "same_id":
                row["id"] = "t2"
        if row["id"] == "w20":
            if mode == "missing":
                continue
            if mode == "separate":
                row["net"] = "island"
        commands.append(command)

    def add(table, key, **data):
        commands.append(
            dict(op="upsert", table=table, record=dict(id=key, source="brief", **data))
        )

    if mode == "separate":
        add("nets", "island", potential="rail")
    if mode == "bypass":
        add(
            "wires",
            "shortcut",
            a="start",
            b="pin2out",
            net="common",
            function="aux",
            number="88",
        )
    if mode.startswith("jumper"):
        a, b = "pin2out", "pin2in"
        if mode == "jumper_reversed":
            a, b = b, a
        add(
            "wires",
            "jump" if mode == "jumper" else "t2",
            a=a,
            b=b,
            net="common",
            function="aux",
            number="89",
        )
    add("channels", "io", port="start", direction="DI", name="Input", terminal="t2")
    cfg["commands"] = commands
    _, s = machine(tmp_path, cfg)
    p, _ = s.workspace.read("taps")
    result = s.reports("taps", "io")["rows"][0]
    rule = next(
        r for r in check(p, "connectivity")["rules"] if r["code"] == "IO_TERMINAL_PATH"
    )
    if mode in {"separate", "bypass", "missing"} or mode.startswith("jumper"):
        assert rule["status"] == "FAIL"
        assert result["status"] == (
            "OPEN" if mode == "missing" else "INVALID_TERMINAL_PATH"
        )
        assert not result["targets"] and not result["outer_wire_ids"]
    else:
        assert rule["status"] == "PASS"
        assert result["targets"] == "field/B20:+"
        assert result["status"] == "CONNECTED" and result["outer_wire_ids"] == "w20"
        if mode == "proposed":
            p._proposed_wires = frozenset({"w2"})
            assert list_rows(p)["io"][0]["status"] == "PROPOSED"


def test_study_independent_totals_and_reopen(tmp_path):
    s, state = create(tmp_path)
    state = send(s, state, example())
    original = state["model_sha256"]
    # Two axes, then a third. A motor cable takes four positions, a
    # discrete sensor takes three, and valve and analog circuits take two.
    names = ["bom", "wires", "terminals", "cables", "cores", "io", "network"]
    assert [s.reports("cell", k)["total"] for k in names] == [31, 52, 17, 8, 17, 4, 2]
    s = Panodraw(Workspace(tmp_path))
    later = send(s, state, extension())
    assert [s.reports("cell", k)["total"] for k in names] == [43, 73, 24, 11, 24, 5, 3]
    result = s.revision("cell", "diff", older_sha256=original)
    assert result["model_sha256"] == later["model_sha256"]
    assert result["older_sha256"] == original
    for k, count in zip(names, [12, 21, 7, 3, 7, 1, 1], strict=True):
        changes = result["report_changes"][k]
        assert not changes["removed"] and not changes["changed"]
        assert len(changes["added"]) == count
        first = s.reports("cell", k, limit=1, older_sha256=original)
        tail = s.reports("cell", k, offset=1, older_sha256=original)
        assert first["total"] == tail["total"] == count
        assert [x["id"] for x in first["rows"] + tail["rows"]] == changes["added"]
        assert first["rows"][0]["before"] is None

    def row(name, key):
        return next(r for r in s.reports("cell", name)["rows"] if r["id"] == key)

    assert row("network", "trunk-link")["connections"] == "P1/N1:OUT > P2/U6:IN"
    assert row("cables", "trunk-link")["link_ids"] == "trunk-link"
    assert not row("cables", "trunk-link")["wire_ids"]
    assert row("cables", "io4")["from_tags"].count("X4:") == 3
    assert row("cores", "io4-sig")["to_tag"] == "Machine/B4:OUT"
    assert row("cores", "io4-sig")["cable_tag"] == "W4"
    assert row("terminals", "io4-sig")["outer_target"] == "Machine/B4:OUT"
    assert row("io", "io4")["terminal_tag"] == "P1/X4:1"
    assert row("io", "io4")["wire_ids"] == "io4-sig-a"
    assert row("io", "io4")["outer_wire_ids"] == "io4-sig-b"
    assert row("io", "io4")["targets"] == "Machine/B4:OUT"
    assert row("io", "io4")["address"] == "X001"
    assert row("io", "io4")["endpoint"] == "P1/A1:X1"


def test_derived_rows_change_on_retag_and_restore(tmp_path):
    s, state = create(tmp_path)
    state = send(s, state, example())
    before = state["model_sha256"]
    model, _ = s.workspace.read("cell")
    cpu = next(x for x in model.devices if x.id == "cpu")
    newer = send(
        s,
        state,
        dict(op="upsert", table="devices", record={**cpu.model_dump(), "tag": "PLC8"}),
    )
    delta = s.revision("cell", "diff", older_sha256=before)
    assert not delta["changes"]["wires"]["changed"]
    changes = delta["report_changes"]
    assert changes["terminals"]["fields"]["io4-sig"] == ["inner_target"]
    assert changes["wires"]["fields"]["io4-sig-a"] == ["from_tag"]
    assert changes["io"]["fields"]["io4"] == ["endpoint"]
    assert changes["bom"]["fields"]["cpu"] == ["tag"]
    assert not changes["cores"]["changed"]
    after = s.reports("cell", "io", older_sha256=before)["rows"][0]
    assert after["before"]["endpoint"] == "P1/A1:X1"
    assert after["after"]["endpoint"] == "P1/PLC8:X1"
    with pytest.raises(ValueError, match="UNKNOWN_REVISION"):
        s.reports("cell", "io", older_sha256="9" * 64)
    s.revision(
        "cell", "restore", older_sha256=before, expected_sha256=newer["model_sha256"]
    )
    assert not s.reports("cell", "io", older_sha256=before)["rows"]


def parallel_panel():
    spec = panel(1, False)
    cmds = [
        x
        for x in spec["commands"]
        if x.get("table") not in ("wires",) and x["op"] != "coupling"
    ]

    def add(table, key, **fields):
        cmds.append(
            dict(
                op="upsert", table=table, record=dict(id=key, source="brief", **fields)
            )
        )

    add("cables", "lead", tag="W10")
    for i in [1, 2, 3, 4]:
        add("cores", f"c{i}", cable="lead", label=str(i), spare=i == 4)
    for i in [1, 2]:
        add(
            "wires",
            f"w{i}",
            a="start",
            b="pin1in",
            net="common",
            function="main",
            cable="lead",
            core=f"c{i}",
            number=str(100 + i),
        )
    spec["commands"] = cmds
    return spec


def test_physical_cores_survive_one_open_terminal(tmp_path):
    _, svc = machine(tmp_path, parallel_panel())
    p, sha = svc.workspace.read("taps")
    tables = list_rows(p)
    terminal = tables["terminals"][0]
    assert terminal["inner_count"] == 2 and terminal["inner_number"] == "101 | 102"
    assert (
        terminal["inner_status"] == "CONNECTED" and terminal["outer_status"] == "OPEN"
    )
    assert terminal["outer_count"] == 0 and not terminal["outer_target"]
    assert tables["cables"][0]["wire_ids"] == "w1 w2"
    assert tables["cables"][0]["spare_core_ids"] == "c4"
    assert tables["cables"][0]["unassigned_core_ids"] == "c3"
    assert [r["status"] for r in tables["cores"]] == [
        "ASSIGNED",
        "ASSIGNED",
        "UNASSIGNED",
        "SPARE",
    ]
    assert len(tables["wires"]) == 2
    directory = tmp_path / "preview"
    write_lists(directory, p)
    assert json.loads((directory / "terminals.json").read_bytes())[0] == terminal
    assert "OPEN" in (directory / "terminals.csv").read_text("utf-8-sig")
    pages = schedules(p, make_scene(p), tables)["terminal-plan"]
    assert sum(t.text == "OPEN" for page in pages for t in page.labels) == 1
    svc.drawing("taps", "build", "open", sha)
    assert svc.verify("taps", "open")["status"] == "PASS"
    sheet = tmp_path / "projects/taps/builds/open/lists/terminal-plan.pdf"
    text = PdfReader(sheet).pages[0].extract_text()
    assert text.count("OPEN") == 1 and all(
        x in text for x in ("101", "102", "W10 / 1", "W10 / 2")
    )
    # An unassigned second record still cannot pass as a second physical lead.
    cmd = dict(
        op="upsert",
        table="wires",
        record=dict(
            id="ghost",
            a="start",
            b="pin1in",
            net="common",
            function="main",
            source="brief",
            number="103",
        ),
    )
    with pytest.raises(ValueError, match="DUPLICATE_CONDUCTOR"):
        invoke(
            svc,
            "design",
            json_bytes(dict(project_id=p.id, expected_sha256=sha, commands=[cmd])),
        )
    assert svc.workspace.read("taps")[1] == sha


def test_restore_removal_and_cable_retag(tmp_path):
    s, state = create(tmp_path)
    base = state["model_sha256"]
    state = send(s, state, example())
    before = state["model_sha256"]
    renamed = send(
        s,
        state,
        dict(
            op="upsert",
            table="cables",
            record=dict(id="io5", tag="W800", source="study"),
        ),
    )
    diff = s.revision("cell", "diff", older_sha256=before)["report_changes"]
    assert diff["cables"]["fields"]["io5"] == ["tag"]
    assert diff["cores"]["fields"]["io5-sig"] == ["cable_tag"]
    assert diff["wires"]["fields"]["io5-sig-b"] == ["cable_tag"]
    assert diff["terminals"]["fields"]["io5-sig"] == ["outer_cable"]
    s.revision(
        "cell", "restore", older_sha256=base, expected_sha256=renamed["model_sha256"]
    )
    delta = s.reports("cell", "cables", older_sha256=before)
    assert delta["total"] == 8
    assert all(x["change"] == "removed" and x["after"] is None for x in delta["rows"])
