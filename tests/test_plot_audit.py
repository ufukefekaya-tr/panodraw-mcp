"""Check exported artifacts without relying on regeneration or manifest digests."""

import csv
import json
import shutil
from pathlib import Path

import ezdxf
import pytest
from pypdf import PdfReader, PdfWriter
from pypdf.generic import FloatObject
from test_behavior import machine, sample

from panodraw_mcp.plot_audit import audit_plots


@pytest.fixture(scope="module")
def fixture(tmp_path_factory):
    cfg = sample()
    _, svc = machine(tmp_path_factory.mktemp("independent"), cfg)
    pid = cfg["create"]["project_id"]
    svc.numbering(pid, svc.workspace.read(pid)[1])
    p, h = svc.workspace.read(pid)
    package = svc.drawing(pid, "build", "probe", h)
    return Path(package["path"]), p, svc


def test_file_checks_are_distinct_from_assessing_the_hardware(fixture):
    root, p, svc = fixture
    audit = audit_plots(root, p)
    assert audit["endpoints"] == 62
    assert audit["terminals"] == audit["terminal_round_trips"] == len(p.terminals)
    assert audit["protective_bonding"] == dict(status="PASS", missing=[])
    result = svc.validate(p.id, scope="iec", build_id="probe")
    checks = {c["code"]: c["status"] for c in result["rules"]}
    assert checks["PROTECTIVE_BONDING_DRAWN_PATH"] == "PASS"
    assert checks["REFERENCE_AND_HYPERLINK_TARGET"] == "PASS"
    assert checks["INSTALLATION_AND_MEASURED_CONTINUITY"] == "NOT_RUN"
    assert checks["SYMBOL_NORMATIVE_REVIEW"] == "NOT_RUN"


@pytest.mark.parametrize(
    "fault,code",
    [
        ("block", "DETACHED"),
        ("missing_label", "TERMINAL_LABEL"),
        ("shift_label", "PDF_LABEL"),
        ("core", "TERMINAL_CORE"),
        ("wire", "PDF_STROKE"),
        ("swap", "WIRE_ENDPOINTS"),
        ("hidden", "WIRE_ID"),
        ("link", "XREF_ZONE"),
        ("return", "BOOK_RETURN"),
        ("row", "BOOK_ROW"),
        ("list", "TERMINAL_SIDE"),
        ("csv", "CSV_CELL"),
    ],
)
def test_independent_artifact_faults(fixture, tmp_path, fault, code):
    src, p, _ = fixture
    root = shutil.copytree(src, tmp_path / "case")
    drawings = root / "TECHNICAL"
    if fault in {"return", "row"}:
        path = root / "project.pdf"
        writer = PdfWriter(clone_from=PdfReader(path))
        n = len(list(drawings.glob("sheet-*.dxf")))
        for ref in writer.pages[n if fault == "return" else 0]["/Annots"]:
            action = ref.get_object()
            if (
                fault == "return"
                or action["/Dest"][0].idnum == writer.pages[n].indirect_reference.idnum
            ):
                action["/Dest"][2] = FloatObject(920)
        with path.open("wb") as file:
            writer.write(file)
    elif fault == "link":
        path = drawings / "drawing.pdf"
        writer = PdfWriter(clone_from=PdfReader(path))
        action = writer.pages[0]["/Annots"][0].get_object()
        action["/Dest"][2] = FloatObject(920)
        with path.open("wb") as file:
            writer.write(file)
    elif fault in {"csv", "list", "core"}:
        path = root / "lists/terminals.csv"
        with path.open(encoding="utf-8-sig", newline="") as file:
            reader = csv.DictReader(file)
            rows = list(reader)
        field = "outer_core" if fault == "core" else "inner_id"
        rows[0][field] = "wrong" if fault == "core" else rows[1][field]
        with path.open("w", encoding="utf-8-sig", newline="") as file:
            csvwriter = csv.DictWriter(file, fieldnames=reader.fieldnames)
            csvwriter.writeheader()
            csvwriter.writerows(rows)
        if fault in {"list", "core"}:
            path = path.with_suffix(".json")
            data = json.loads(path.read_bytes())
            data[0][field] = rows[0][field]
            path.write_text(json.dumps(data), encoding="utf8")
    else:
        path = drawings / "sheet-0001.dxf"
        doc = ezdxf.readfile(path)
        msp = doc.modelspace()
        line = msp.query('LINE[layer=="PD_WIRES"]')[0]
        if fault == "wire":
            line.dxf.start = (line.dxf.start.x, line.dxf.start.y + 1)
        elif fault == "block":
            sym = next(
                e
                for e in msp.query("INSERT")
                if e.get_xdata("PANODRAW_SYMBOL")[2].value == "terminal"
            )
            sym.translate(2, 0, 0)
        elif fault in {"missing_label", "shift_label"}:
            strips = {s.id: s.tag for s in p.strips}
            tags = {f"{strips[t.strip]}:{t.position}" for t in p.terminals}
            label = next(e for e in msp.query("TEXT") if e.dxf.text in tags)
            if fault == "missing_label":
                msp.delete_entity(label)
            else:
                label.translate(20, 0, 0)
        elif fault == "hidden":
            doc.layers.get("PD_WIRES").off()
        else:
            tags = line.get_xdata("PANODRAW")
            line.set_xdata("PANODRAW", [tags[0], tags[2], tags[1]])
        doc.saveas(path)
    with pytest.raises(ValueError, match="PLOT_AUDIT_" + code):
        audit_plots(root, p)


@pytest.mark.parametrize("language", ["en", "tr"])
def test_unconnected_pe_section_is_listed_but_no_bond_is_assumed(tmp_path, language):
    cfg = sample()
    cfg["create"]["profile"]["language"] = language
    for cmd in cfg["commands"]:
        if cmd.get("table") == "ports" and cmd["record"]["id"] == "supply-PE":
            cmd["record"]["pe_origin"] = False
    _, svc = machine(tmp_path, cfg)
    pid = cfg["create"]["project_id"]
    p, h = svc.workspace.read(pid)
    svc.numbering(pid, h)
    p, h = svc.workspace.read(pid)
    root = Path(svc.drawing(pid, "build", "disconnected", h)["path"])
    pdf = PdfReader(root / "project.pdf")
    pages = [page.extract_text() for page in pdf.pages]
    target = next(i for i, text in enumerate(pages) if "NOT_RUN" in text)
    warnings = (
        ("! PE kaynağı doğrulanmadı", "! PE izi belgesiz")
        if language == "tr"
        else ("! PE source unverified", "! PE unverified")
    )
    for message in warnings:
        i = next(i for i, text in enumerate(pages) if message in text)
        assert any(
            annot.get_object()["/Dest"][0].idnum
            == pdf.pages[target].indirect_reference.idnum
            for annot in pdf.pages[i]["/Annots"]
        )
    assert any(
        annot.get_object()["/Dest"][0].idnum == pdf.pages[0].indirect_reference.idnum
        for annot in pdf.pages[target]["/Annots"]
    )
    result = audit_plots(root, p)
    assert result["protective_bonding"]["status"] == "NOT_RUN"
    report = svc.validate(pid, scope="iec", build_id="disconnected")
    rule = next(
        r for r in report["rules"] if r["code"] == "PROTECTIVE_BONDING_MODEL_PATH"
    )
    assert rule["status"] == "NOT_RUN"
    assert any(
        "motor-PE" in x["ports"]
        and "x1PE" in x["terminals"]
        and x["terminal_tags"]
        and all(x["wire_numbers"])
        for x in rule["open_paths"]
    )
    assert "PE" in "".join(
        pg.extract_text()
        for pg in PdfReader(root / "lists/schedules.pdf").pages
        if "NOT_RUN" in pg.extract_text()
    )
