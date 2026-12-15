import json
from pathlib import Path

import ezdxf
import pytest
from pypdf import PdfReader, PdfWriter

from panodraw_mcp.output import list_rows
from panodraw_mcp.store import file_digest, json_bytes


@pytest.mark.parametrize(
    "failure", ["untethered_io", "inner_side_only", "reversed_terminal"]
)
def test_incomplete_field_channel_rejected(active, failure):
    s, call, status = active
    p, sha = s.workspace.read("demo-panel")
    commands = []
    if failure == "untethered_io":
        port = {"id": "di-7", "device": "plc", "label": "DI 7", "source": "demo"}
        io = {
            "id": "extra",
            "port": "di-7",
            "direction": "DI",
            "name": "Extra input",
            "source": "demo",
        }
        commands = [
            {"op": "upsert", "table": table, "record": data}
            for table, data in [("ports", port), ("channels", io)]
        ]
    if failure == "inner_side_only":
        commands = [{"op": "remove", "table": "wires", "id": "s-field"}]
    if failure == "reversed_terminal":
        t = p.terminals[0].model_dump()
        t["inner"], t["outer"] = t["outer"], t["inner"]
        commands = [{"op": "upsert", "table": "terminals", "record": t}]
    result = call(
        "design", project_id="demo-panel", expected_sha256=sha, commands=commands
    )
    assert (
        call("validate", project_id="demo-panel", scope="connectivity")["status"]
        == "FAIL"
    )
    with pytest.raises(ValueError, match="DRAWING_REQUIRES"):
        call(
            "drawing",
            project_id="demo-panel",
            operation="build",
            build_id="bad",
            expected_sha256=result["model_sha256"],
        )


def test_terminal_number_updates_schedules(active):
    s, call, status = active
    call(
        "numbering",
        project_id="demo-panel",
        expected_sha256=status["model_sha256"],
        kind="terminal",
        start=42,
        ids=["term-1"],
    )
    rows = list_rows(s.workspace.read("demo-panel")[0])
    assert rows["terminals"][0]["position"] == "42"
    affected = [r for r in rows["wires"] if r["id"] in ("s-field", "s-panel")]
    assert all("X1:42" in r["from_tag"] or "X1:42" in r["to_tag"] for r in affected)
    assert any(r["tag"] == "X1:42" for r in rows["bom"])


@pytest.mark.parametrize("kind", ["pdf", "dxf"])
def test_rehashed_invisible_artifacts_are_rejected(active, kind):
    _, call, status = active
    result = call(
        "drawing",
        project_id="demo-panel",
        expected_sha256=status["model_sha256"],
        operation="build",
        build_id="tamper",
    )
    folder = Path(result["path"])
    if kind == "pdf":
        name = "TECHNICAL/drawing.pdf"
        pdf = PdfWriter(clone_from=PdfReader(folder / name))
        page = pdf.pages[0]
        content = page.get_contents()
        content.operations = [
            (args, b"n" if op == b"S" else op) for args, op in content.operations
        ]
        page.replace_contents(content)
        pdf.write(folder / name)
    else:
        name = "TECHNICAL/sheet-0001.dxf"
        doc = ezdxf.readfile(folder / name)
        msp = doc.modelspace()
        msp.delete_entity(
            next(
                e for e in msp if e.dxftype() == "LINE" and e.dxf.layer == "PD_SYMBOLS"
            )
        )
        doc.saveas(folder / name)
    manifest_path = folder / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest["artifacts"][name] = file_digest(folder / name)
    manifest_path.write_bytes(json_bytes(manifest))
    with pytest.raises(
        ValueError, match="PDF_RECOMPILED_BYTES_MISMATCH|DXF_SYMBOL_MISMATCH"
    ):
        call("verify", project_id="demo-panel", build_id="tamper")
