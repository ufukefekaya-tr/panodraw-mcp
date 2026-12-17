"""Read labels at their actual title-block positions, independent of lane labels."""

from dataclasses import replace

import pytest
from pypdf import PdfReader
from test_machine_pages import installation as installation

from panodraw_mcp.document import has_sheet_caption, name_sheets, sheet_title_lines
from panodraw_mcp.output import inspect_layout, inspect_pdf, make_pdf
from panodraw_mcp.scene import Page, make_scene
from panodraw_mcp.typography import TECHNICAL_FONT, drawing_font, text_width


def test_packed_names_are_ordered_and_numbered_only_when_repeated():
    pages = [Page(i, "control", "", 420, 297) for i in range(1, 4)]
    name_sheets(pages, [["Dry", "Wash", "Dry"], ["Heat"], ["Dry", "Wash"]])
    assert [pg.title for pg in pages] == [
        "Dry · Wash (1/2)",
        "Heat",
        "Dry · Wash (2/2)",
    ]


def test_oversized_title_preserves_end_functions_and_signals_omissions():
    titles = [f"Zone {n} temperature input" for n in range(18)]
    with drawing_font(TECHNICAL_FONT):
        lines = sheet_title_lines(" · ".join(titles))
        assert lines == [titles[0] + " (+16)", titles[-1]]
        assert all(text_width(line, 2.5) <= 125 for line in lines)


@pytest.mark.parametrize("paper", ["A3", "A4"])
def test_caption_matches_packed_functions_including_same_family(installation, paper):
    _, model, _ = installation
    profile = model.profile.model_copy(update={"paper": paper})
    changed = model.model_copy(update={"profile": profile})
    by_name = {f.title: f for f in changed.functions}
    pages = make_scene(changed)
    inspect_layout(pages)
    both = set()
    for page in pages:
        headings = list(
            dict.fromkeys(
                t.text
                for t in page.labels
                if t.y == page.height - 25 and t.text in by_name
            )
        )
        assert headings
        if len(headings) > 1:
            both.add(len({by_name[name].family for name in headings}) > 1)
        assert page.title.startswith(" · ".join(headings))
        assert has_sheet_caption(page)
    if paper == "A3":
        assert both == {False, True}


def test_rename_propagates_to_bookmark_and_both_title_lines(installation, tmp_path):
    _, model, _ = installation
    functions = [
        f.model_copy(update={"title": "Clamp actuator " + f.id})
        if f.family == "valve_control"
        else f
        for f in model.functions
    ]
    changed = model.model_copy(update={"functions": functions})
    pages = make_scene(changed)
    pdf = tmp_path / "schematic.pdf"
    make_pdf(pdf, pages)
    inspect_pdf(pdf, pages)
    reader = PdfReader(pdf)
    target = next(pg for pg in pages if "Clamp actuator" in pg.title)
    assert (
        reader.outline[target.ordinal - 1].title == f"{target.ordinal}. {target.title}"
    )
    assert has_sheet_caption(target)
    pg = next(pg for pg in pages if any(t.y == 41.25 for t in pg.labels))
    labels = [replace(t, text="wrong") if t.y == 41.25 else t for t in pg.labels]
    assert not has_sheet_caption(replace(pg, labels=labels))


@pytest.mark.parametrize(
    "language,caption", [("tr", "DC DAĞITIMI"), ("en", "DC CONSUMERS")]
)
def test_printed_family_does_not_change_model_keys(installation, language, caption):
    _, model, _ = installation
    profile = model.profile.model_copy(update={"language": language})
    page = next(
        p
        for p in make_scene(model.model_copy(update={"profile": profile}))
        if p.family == "dc_consumers"
    )
    assert caption in {label.text for label in page.labels if label.y < 35}
    assert page.family == "dc_consumers"
