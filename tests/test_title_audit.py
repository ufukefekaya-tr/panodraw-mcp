"""Adversarial title checks on a real export, without regenerating from the scene."""

import shutil

import pytest
from pypdf import PdfReader, PdfWriter
from test_behavior import machine, sample
from test_plot_audit import fixture as fixture

from panodraw_mcp.captions import format_caption
from panodraw_mcp.document import flag_untraced_pe, flow_frame, has_sheet_caption
from panodraw_mcp.output import inspect_layout
from panodraw_mcp.plot_audit import audit_plots
from panodraw_mcp.scene import Page, make_scene
from panodraw_mcp.typography import TECHNICAL_FONT, drawing_font, text_width


def test_long_single_identifier_fits_without_loss():
    with drawing_font(TECHNICAL_FONT):
        cap = format_caption(("M" * 49,))
        assert not cap.overflow and len(cap.lines) == 2
        assert "".join(cap.lines) == "M" * 49
        assert all(text_width(line, 2.5) <= 125 for line in cap.lines)


def test_literal_separator_in_one_function_is_not_three_functions():
    with drawing_font(TECHNICAL_FONT):
        cap = format_caption(("W" * 50 + " · Y · " + "M" * 50,), " (12/28)")
        assert cap.overflow and cap.lines[1].endswith(" (12/28)")
        assert "(+" not in cap.lines[0] and "..." in cap.lines[1]


def test_number_survives_overflow_in_plan_and_sheet(tmp_path):
    case = sample()
    title = " ".join(["MAIN"] * 31)
    for cmd in case["commands"]:
        if cmd.get("table") == "functions":
            cmd["record"]["title"] = title
    _, svc = machine(tmp_path, case)
    pid = case["create"]["project_id"]
    model, _ = svc.workspace.read(pid)
    plan = svc.drawing(pid)["profiles"]["TECHNICAL"]
    for i, (pg, meta) in enumerate(zip(make_scene(model), plan, strict=True), 1):
        assert meta["title"] == f"{title} ({i}/2)"
        assert meta["title_overflow"] and meta["title_lines"][-1].endswith(f" ({i}/2)")
        assert has_sheet_caption(pg)


def test_proposal_does_not_hide_pe_warning_or_change_the_title(fixture):
    _, p, _ = fixture
    model = p.model_copy(
        update={"profile": p.profile.model_copy(update={"language": "en"})}
    )
    model._proposed_wires = frozenset(w.id for w in p.wires)
    pages = make_scene(model)
    page = pages[0]
    page.labels = [t for t in page.labels if t.pe_key is None]
    flag_untraced_pe(model, page, {w.id: "group" for w in p.wires})
    assert any("PROPOSED" in t.text for t in page.labels)
    assert any(t.pe_key == "group" for t in page.labels)
    assert "PROPOSED" not in page.title
    inspect_layout(pages)


@pytest.mark.parametrize(
    "family,translated",
    [
        ("plc_io", "PLC GİRİŞ / ÇIKIŞ"),
        ("pump_control", "POMPA KUMANDASI"),
        ("motor_feedback", "MOTOR GERİ BESLEMESİ"),
    ],
)
def test_turkish_caption(fixture, family, translated):
    _, p, _ = fixture
    model = p.model_copy(
        update={"profile": p.profile.model_copy(update={"language": "tr"})}
    )
    pg = Page(1, family, "Test", 420, 297)
    with drawing_font(TECHNICAL_FONT):
        flow_frame(model, pg, 1)
    assert translated in {t.text for t in pg.labels if t.y == 25.2}


@pytest.mark.parametrize("name", ["Updated functional name", "MOTOR POWER"])
def test_stale_plots_rejected_even_if_scene_and_files_agree(fixture, name):
    folder, p, _ = fixture
    changed = p.model_copy(
        update={
            "functions": [fn.model_copy(update={"title": name}) for fn in p.functions]
        }
    )
    with pytest.raises(ValueError, match="PLOT_AUDIT_BOOKMARK"):
        audit_plots(folder, changed)


@pytest.mark.parametrize("file", ["project.pdf", "TECHNICAL/drawing.pdf"])
def test_bookmark_target_matters_even_with_correct_text(fixture, tmp_path, file):
    folder, p, _ = fixture
    root = tmp_path / "bad"
    shutil.copytree(folder, root)
    pdf = root / file
    reader = PdfReader(pdf)
    writer = PdfWriter(clone_from=reader)
    item = writer.root_object["/Outlines"]["/First"]
    target = item["/Dest"] if "/Dest" in item else item["/A"]["/D"]
    target[0] = writer.pages[1].indirect_reference
    with pdf.open("wb") as out:
        writer.write(out)
    with pytest.raises(ValueError, match="PLOT_AUDIT_BOOKMARK 1"):
        audit_plots(root, p)
