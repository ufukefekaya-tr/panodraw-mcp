"""Draw, inspect and transactionally publish review artifacts."""

from __future__ import annotations

import csv
import json
import math
import shutil
import tempfile
from collections import Counter
from importlib.metadata import version
from io import BytesIO
from itertools import combinations
from pathlib import Path

import ezdxf
from pypdf import PdfReader
from pypdf.generic import ContentStream
from reportlab.pdfgen.canvas import Canvas

from .integrity import require_integrity
from .model import Project, index
from .project_codec import decode_project
from .scene import (
    Page,
    layout_strokes,
    make_scene,
    shape_payload,
    snapshot,
    stroke_hits_box,
)
from .store import Workspace, digest, file_digest, json_bytes
from .symbol_output import draw_shapes, inspect_shapes, visible, write_shapes
from .typography import (
    FONT_FILES,
    FONT_PATH,
    TECHNICAL_FONT,
    TECHNICAL_FONT_LICENSE,
    ensure_font,
    text_face,
    text_width,
)

MM = 72 / 25.4


def engine_binding() -> dict:
    package = Path(__file__).parent
    files = (
        "automation.py",
        "controls.py",
        "diagrams.py",
        "document.py",
        "engineering.py",
        "iec.py",
        "integrity.py",
        "model.py",
        "project_codec.py",
        "migration.py",
        "reconciliation.py",
        "output.py",
        "scene.py",
        "symbol_output.py",
        "symbols.py",
        "technical-symbols.json",
        "typography.py",
    )
    return {
        "panodraw_version": version("panodraw-mcp"),
        "source_sha256": digest(
            json_bytes(
                {
                    name: digest((package / name).read_text("utf-8").encode())
                    for name in files
                }
            )
        ),
        "renderer_versions": {
            name: version(name) for name in ("ezdxf", "reportlab", "pypdf")
        },
        "font_sha256": {font: file_digest(path) for font, path in FONT_FILES.items()},
    }


APPID = "PANODRAW"
VIEWS = ("TECHNICAL",)
LAYERS = {
    "wire": "PD_WIRES",
    "link": "PD_LINKS",
    "terminal": "PD_TERMINALS",
    "symbol": "PD_SYMBOLS",
    "frame": "PD_FRAME",
}


def measure(text: str, size: float, limit: float, font: str) -> float:
    measured = text_width(text, size, font)
    if measured > limit:
        raise ValueError(f"LABEL_DOES_NOT_FIT {text}")
    return measured


def coord(value):
    return round(float(value), 5)


def pen(kind: str) -> int:
    """Hundredths of a millimetre, shared by the PDF and DXF plot styles."""
    return {"frame": 18, "wire": 25, "link": 25, "terminal": 35, "symbol": 35}[kind]


def make_pdf(path: Path | BytesIO, pages: list[Page]):
    pdf = Canvas(
        str(path) if isinstance(path, Path) else path, invariant=1, pageCompression=1
    )
    pdf.setTitle("Panodraw review draft")
    destinations = {page.ordinal: set() for page in pages}
    for page in pages:
        for label in page.labels:
            if label.target_page is not None:
                destinations[label.target_page].add(label.target_xy)
    for page in pages:
        pdf.setPageSize((page.width * MM, page.height * MM))
        pdf.bookmarkPage(f"sheet-{page.ordinal}")
        pdf.addOutlineEntry(f"{page.ordinal}. {page.title}", f"sheet-{page.ordinal}")
        for stroke in page.strokes:
            pdf.setLineWidth(pen(stroke.kind) / 100 * MM)
            if stroke.kind == "link":
                pdf.setDash([2.0 * MM, 1.0 * MM])
            pdf.line(*(v * MM for xy in (stroke.a, stroke.b) for v in xy))
            if stroke.kind == "link":
                pdf.setDash()
        draw_shapes(pdf, page.shapes, MM)
        pdf.setLineWidth(0.25 * MM)
        for x, y in page.marks:
            pdf.circle(x * MM, y * MM, 0.75 * MM, stroke=1)
        for label in page.labels:
            measured = measure(label.text, label.size, label.width, page.font)
            font = text_face(label.text, page.font)
            pdf.setFont(font, label.size * MM * 1000 / ensure_font(font).capHeight)
            pdf.drawString(label.x * MM, label.y * MM, label.text)
            if label.target_page is not None:
                x, y = label.target_xy
                key = f"loc-{label.target_page}-{x:.5f}-{y:.5f}"
                # Named destinations are defined from the known final page before PDF serialization.
                pdf.linkRect(
                    "",
                    key,
                    (
                        label.x * MM,
                        (label.y - 0.5) * MM,
                        (label.x + measured) * MM,
                        (label.y + label.size) * MM,
                    ),
                    relative=0,
                    thickness=0,
                )
        for x, y in sorted(destinations[page.ordinal]):
            key = f"loc-{page.ordinal}-{x:.5f}-{y:.5f}"
            pdf.bookmarkPage(key, fit="XYZ", left=x * MM, top=y * MM + 36, zoom=0)
        pdf.showPage()
    pdf.save()


def dxf_style(font: str) -> str:
    return "PD_TECHNICAL" if font == TECHNICAL_FONT else "PD_FALLBACK"


def make_dxf(path: Path, page: Page):
    doc = ezdxf.new("R2010", units=4)
    doc.ezdxf_metadata()["CREATED_BY_EZDXF"] = f"ezdxf {ezdxf.__version__} via Panodraw"
    doc.appids.new(APPID)
    for name in (*LAYERS.values(), "PD_LABELS"):
        doc.layers.new(name, dxfattribs={"color": 7})
    doc.linetypes.new(
        "PD_CABLE_LINK",
        dxfattribs={"description": "Connector-level cable", "pattern": [3, 2, -1]},
    )
    for font, font_path in FONT_FILES.items():
        doc.styles.new(dxf_style(font), dxfattribs={"font": font_path.name})
    msp = doc.modelspace()
    for line in page.strokes:
        ent = msp.add_line(
            line.a,
            line.b,
            dxfattribs={
                "layer": LAYERS[line.kind],
                "lineweight": pen(line.kind),
                "linetype": "PD_CABLE_LINK" if line.kind == "link" else "CONTINUOUS",
            },
        )
        if line.identity:
            ent.set_xdata(
                APPID, [(1000, v) for v in (line.identity, line.start, line.end)]
            )
    write_shapes(doc, msp, page.shapes)
    for x, y in page.marks:
        msp.add_circle(
            (x, y), 0.75, dxfattribs={"layer": LAYERS["symbol"], "lineweight": 25}
        )
    for label in page.labels:
        msp.add_text(
            label.text,
            height=label.size,
            dxfattribs={
                "layer": "PD_LABELS",
                "insert": (label.x, label.y),
                "style": dxf_style(text_face(label.text, page.font)),
            },
        )
    previous_setting = ezdxf.options.write_fixed_meta_data_for_testing
    try:
        ezdxf.options.write_fixed_meta_data_for_testing = True
        doc.saveas(path)
    finally:
        ezdxf.options.write_fixed_meta_data_for_testing = previous_setting


def list_rows(p: Project) -> dict:
    ports = index(p, "ports")
    devices = index(p, "devices")
    strips = index(p, "strips")
    wires = index(p, "wires")
    cables = index(p, "cables")
    terminal_tags = {
        side: (strips[t.strip], t.position, direction)
        for t in p.terminals
        for side, direction in ((t.inner, "IN"), (t.outer, "OUT"))
    }
    terminal_device_tags = {
        ports[ref].device: f"{strip.tag}:{position}"
        for ref, (strip, position, _) in terminal_tags.items()
    }

    def tag(ref):
        if ref in terminal_tags:
            strip, position, direction = terminal_tags[ref]
            return f"{strip.enclosure}/{strip.tag}:{position}:{direction}"
        port = ports[ref]
        d = devices[port.device]
        return f"{d.enclosure}/{d.tag}:{port.physical_pin or port.label}"

    tables = {
        "bom": [
            dict(d.model_dump(), tag=terminal_device_tags.get(d.id, d.tag), quantity=1)
            for d in p.devices
            if d.kind != "boundary"
        ],
        "wires": [
            dict(w.model_dump(exclude={"medium"}), from_tag=tag(w.a), to_tag=tag(w.b))
            for w in p.wires
            if w.medium == "conductor"
        ],
        "cables": [c.model_dump() for c in p.cables],
        "network": [
            dict(
                id=s.id,
                protocol=s.protocol,
                cable=s.cable,
                cable_tag=cables[s.cable].tag,
                function=s.function,
                source=s.source,
                connections="; ".join(
                    f"{tag(wires[k].a)} > {tag(wires[k].b)}" for k in s.wires
                ),
                wire_ids=" ".join(s.wires),
            )
            for s in p.network_segments
        ],
        "cores": [
            dict(
                c.model_dump(),
                wire=next((w.id for w in p.wires if w.core == c.id), None),
            )
            for c in p.cores
        ],
        "terminals": [
            dict(
                t.model_dump(),
                strip_tag=strips[t.strip].tag,
                inner_tag=tag(t.inner),
                outer_tag=tag(t.outer),
            )
            for t in p.terminals
        ],
        "io": [dict(c.model_dump(), endpoint=tag(c.port)) for c in p.channels],
    }
    return {k: sorted(v, key=lambda row: row["id"]) for k, v in tables.items()}


def csv_cell(x):
    # Keep user-provided tags inert when a schedule is opened in a spreadsheet.
    if isinstance(x, str) and x.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + x
    return x


def write_lists(folder: Path, project: Project):
    tables = list_rows(project)
    CSV_FIELDS = {
        "bom": (
            "id",
            "tag",
            "kind",
            "enclosure",
            "source",
            "description",
            "manufacturer",
            "model",
            "part_source",
            "service_state",
            "phase_count",
            "quantity",
        ),
        "wires": (
            "id",
            "net",
            "function",
            "a",
            "b",
            "source",
            "number",
            "cable",
            "core",
            "from_tag",
            "to_tag",
        ),
        "cables": ("id", "tag", "source"),
        "network": (
            "id",
            "protocol",
            "cable",
            "cable_tag",
            "function",
            "source",
            "connections",
            "wire_ids",
        ),
        "cores": ("id", "cable", "label", "source", "wire"),
        "terminals": (
            "id",
            "strip",
            "position",
            "inner",
            "outer",
            "source",
            "strip_tag",
            "inner_tag",
            "outer_tag",
        ),
        "io": (
            "id",
            "port",
            "direction",
            "name",
            "source",
            "terminal",
            "address",
            "address_source",
            "spare",
            "endpoint",
        ),
    }
    folder.mkdir()
    for key, rows in tables.items():
        (folder / f"{key}.json").write_bytes(json_bytes(rows))
        with (folder / f"{key}.csv").open("w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_FIELDS[key])
            writer.writeheader()
            writer.writerows({k: csv_cell(v) for k, v in row.items()} for row in rows)


def segment(a, b):
    return tuple(coord(v) for xy in (a, b) for v in xy[:2])


def inspect_dxf(path: Path, page: Page):
    doc = ezdxf.readfile(path)
    expected = Counter()
    for s in page.strokes:
        if s.identity and s.kind != "symbol":
            expected[
                (LAYERS[s.kind], (s.identity, s.start, s.end), segment(s.a, s.b))
            ] += 1
    actual = Counter()
    labels = Counter()
    marks = Counter()
    symbols = Counter()
    refs = []
    known = {
        **{layer: {"LINE"} for layer in LAYERS.values()},
        LAYERS["symbol"]: {"LINE", "CIRCLE"},
        "PD_LABELS": {"TEXT"},
    }
    for font, font_path in FONT_FILES.items():
        if doc.styles.get(dxf_style(font)).dxf.font != font_path.name:
            raise ValueError(f"DXF_TEXT_FONT_MISMATCH {path.name}")
    for e in doc.modelspace():
        if e.dxftype() == "INSERT":
            refs.append(e)
            continue
        plotted = visible(doc, e)
        if e.dxftype() not in known.get(e.dxf.layer, ()):
            raise ValueError(f"DXF_UNEXPECTED_PLOTTED_ENTITY {path.name}")
        if e.dxftype() == "LINE" and e.dxf.layer in LAYERS.values():
            kind = next(k for k, v in LAYERS.items() if v == e.dxf.layer)
            if e.dxf.lineweight != pen(kind):
                raise ValueError(f"DXF_PEN_MISMATCH {path.name}")
        if e.dxf.layer in (LAYERS["wire"], LAYERS["link"], LAYERS["terminal"]):
            if e.dxftype() != "LINE" or not plotted or not e.has_xdata(APPID):
                raise ValueError(f"DXF_NONCONDUCTOR_OR_HIDDEN {path.name}")
            expected_type = (
                "PD_CABLE_LINK" if e.dxf.layer == LAYERS["link"] else "CONTINUOUS"
            )
            if e.dxf.linetype != expected_type:
                raise ValueError(f"DXF_LINK_STYLE_MISMATCH {path.name}")
            tags = tuple(t.value for t in e.get_xdata(APPID) if t.code == 1000)
            a, b = tuple(e.dxf.start), tuple(e.dxf.end)
            actual[(e.dxf.layer, tags, segment(a, b))] += 1
        if (
            e.dxftype() == "LINE"
            and e.dxf.layer in (LAYERS["symbol"], LAYERS["frame"])
            and plotted
        ):
            tags = (
                tuple(t.value for t in e.get_xdata(APPID) if t.code == 1000)
                if e.has_xdata(APPID)
                else ()
            )
            symbols[
                (e.dxf.layer, tags, segment(tuple(e.dxf.start), tuple(e.dxf.end)))
            ] += 1
        if e.dxftype() == "TEXT" and e.dxf.layer == "PD_LABELS" and plotted:
            labels[
                (
                    e.dxf.text,
                    coord(e.dxf.insert.x),
                    coord(e.dxf.insert.y),
                    coord(e.dxf.height),
                    e.dxf.style,
                )
            ] += 1
        if e.dxftype() == "CIRCLE" and e.dxf.layer == LAYERS["symbol"] and plotted:
            if e.dxf.lineweight != 25:
                raise ValueError(f"DXF_PORT_MARK_PEN_MISMATCH {path.name}")
            marks[
                (coord(e.dxf.center.x), coord(e.dxf.center.y), coord(e.dxf.radius))
            ] += 1
    inspect_shapes(doc, refs, page.shapes, path.name)
    if actual != expected:
        raise ValueError(f"DXF_CONDUCTOR_MISMATCH {path.name}")
    if symbols != Counter(
        (
            LAYERS[s.kind],
            (s.identity, s.start, s.end) if s.identity else (),
            segment(s.a, s.b),
        )
        for s in page.strokes
        if s.kind in {"symbol", "frame"}
    ):
        raise ValueError(f"DXF_SYMBOL_MISMATCH {path.name}")
    if labels != Counter(
        (
            x.text,
            coord(x.x),
            coord(x.y),
            coord(x.size),
            dxf_style(text_face(x.text, page.font)),
        )
        for x in page.labels
    ):
        raise ValueError(f"DXF_LABEL_MISMATCH {path.name}")
    if marks != Counter((coord(x), coord(y), 0.75) for x, y in page.marks):
        raise ValueError(f"DXF_PORT_MARK_MISMATCH {path.name}")
    return (
        {tags[0] for layer, tags, _ in actual if layer == LAYERS["wire"]},
        {tags[0] for layer, tags, _ in actual if layer == LAYERS["link"]},
    )


def inspect_pdf(path: Path, pages: list[Page]):
    ensure_font()
    expected_pdf = BytesIO()
    make_pdf(expected_pdf, pages)
    if digest(expected_pdf.getvalue()) != file_digest(path):
        raise ValueError("PDF_RECOMPILED_BYTES_MISMATCH")
    pdf = PdfReader(path)
    if len(pdf.pages) != len(pages) or len(pdf.outline) != len(pages):
        raise ValueError("PDF_PAGE_COUNT_OR_OUTLINE_MISMATCH")
    ids = {p.indirect_reference.idnum: idx for idx, p in enumerate(pdf.pages, 1)}
    links = 0
    for p, planned in zip(pdf.pages, pages, strict=True):
        if any(
            not math.isclose(float(a), b * MM, abs_tol=0.02)
            for a, b in zip(
                (p.mediabox.width, p.mediabox.height),
                (planned.width, planned.height),
                strict=True,
            )
        ):
            raise ValueError("PDF_PAPER_SIZE_MISMATCH")
        ops = ContentStream(p.get_contents(), pdf).operations
        strokes = Counter()
        previous = None
        for args, op in ops:
            if op == b"m":
                previous = tuple(float(v) / MM for v in args)
            if op == b"l" and previous is not None:
                pt = tuple(float(v) / MM for v in args)
                strokes[tuple(round(x, 2) for x in (*previous, *pt))] += 1
                previous = pt
        for s in planned.strokes:
            key = tuple(round(x, 2) for x in (*s.a, *s.b))
            if not strokes[key]:
                raise ValueError(
                    f"PDF_VISIBLE_STROKE_MISSING {planned.ordinal} {s.identity}"
                )
            strokes[key] -= 1
        got_text = Counter(
            " ".join(x.split()) for x in p.extract_text().splitlines() if x.strip()
        )
        want_text = Counter(" ".join(x.text.split()) for x in planned.labels)
        if want_text - got_text:
            raise ValueError(f"PDF_TEXT_MISSING {planned.ordinal}")
        expected = [x for x in planned.labels if x.target_page is not None]
        actual = [v.get_object() for v in p.get("/Annots", [])]
        if len(actual) != len(expected):
            raise ValueError(f"PDF_LINK_COUNT_MISMATCH {planned.ordinal}")
        for annot, label in zip(actual, expected, strict=True):
            dest = annot["/Dest"]
            x, y = label.target_xy
            if (
                ids.get(dest[0].idnum) != label.target_page
                or str(dest[1]) != "/XYZ"
                or not math.isclose(float(dest[2]), x * MM, abs_tol=0.02)
                or not math.isclose(float(dest[3]), y * MM + 36, abs_tol=0.02)
            ):
                raise ValueError(
                    f"PDF_LINK_TARGET_MISMATCH {planned.ordinal} {label.text}"
                )
        links += len(actual)
    return links


def build(workspace: Workspace, project_id: str, build_id: str, expected: str) -> dict:
    from .engineering import check

    with workspace.lock():
        p, sha = workspace.read(project_id)
        if sha != expected:
            raise ValueError("STALE_MODEL")
        require_integrity(p)
        if not p.wires or check(p, "connectivity")["status"] == "FAIL":
            raise ValueError("DRAWING_REQUIRES_VALID_CONNECTED_NETS")
        target = workspace.build_path(project_id, build_id)
        if target.exists():
            raise FileExistsError(f"OUTPUT_EXISTS {build_id}")
        target.parent.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".stage-", dir=target.parent) as name:
            # The work package is moved only once all files pass readback.
            folder = Path(name) / "artifact"
            folder.mkdir()
            ensure_font()
            model_payload = workspace.inside(
                "projects", project_id, "project.json"
            ).read_bytes()
            if digest(model_payload) != sha:
                raise ValueError("STALE_MODEL")
            (folder / "model.json").write_bytes(model_payload)
            for view in VIEWS:
                pages = make_scene(p, view)
                sub = folder / view
                sub.mkdir()
                make_pdf(sub / "drawing.pdf", pages)
                for page in pages:
                    make_dxf(sub / f"sheet-{page.ordinal:04}.dxf", page)
            write_lists(folder / "lists", p)
            font_dir = folder / "fonts"
            font_dir.mkdir()
            for path in (
                *FONT_FILES.values(),
                TECHNICAL_FONT_LICENSE,
                FONT_PATH.with_name("bitstream-vera-license.txt"),
            ):
                shutil.copyfile(path, font_dir / path.name)
            results = inspect_outputs(folder, p)
            if workspace.read(project_id)[1] != sha:
                raise ValueError("STALE_MODEL")
            manifest = {
                "schema_version": "panodraw.review-manifest/v1",
                "project_id": project_id,
                "revision": p.revision,
                "model_sha256": sha,
                "status": "REVIEW_DRAFT",
                "construction_release": False,
                "engine": engine_binding(),
                "profiles": results,
                "artifacts": {
                    f.relative_to(folder).as_posix(): file_digest(f)
                    for f in sorted(folder.rglob("*"))
                    if f.is_file()
                },
            }
            (folder / "manifest.json").write_bytes(json_bytes(manifest))
            folder.rename(target)
    return {"build_id": build_id, "path": str(target), **manifest}


def check_contacts(page: Page):
    """Permit ordinary crossings, but never imply a junction at a bend or unrelated pin."""
    segments = [s for s in page.strokes if s.kind in {"wire", "terminal"}]
    ends = {}
    # Each physical path is emitted in port order. Interior vertices are bends.
    for edge in segments:
        key = (edge.kind, edge.identity)
        first = key not in ends
        ends.setdefault(key, {})[edge.a] = edge.start if first else None
        ends[key][edge.b] = edge.end
    for a, b in combinations(segments, 2):
        ka, kb = (a.kind, a.identity), (b.kind, b.identity)
        if ka == kb:
            continue
        xmin = max(min(a.a[0], a.b[0]), min(b.a[0], b.b[0]))
        xmax = min(max(a.a[0], a.b[0]), max(b.a[0], b.b[0]))
        ymin = max(min(a.a[1], a.b[1]), min(b.a[1], b.b[1]))
        ymax = min(max(a.a[1], a.b[1]), max(b.a[1], b.b[1]))
        if xmin > xmax or ymin > ymax:
            continue
        point = (xmin, ymin)
        if point == (xmax, ymax):
            if point not in (a.a, a.b, b.a, b.b):
                continue
            pin = ends[ka].get(point)
            if pin and pin == ends[kb].get(point):
                continue
        raise ValueError(
            f"AMBIGUOUS_CONDUCTOR_CONTACT {page.ordinal} {a.identity} {b.identity} {point}"
        )


def inspect_layout(pages: list[Page]):
    edges = set()
    for page in pages:
        check_contacts(page)
        boxes = []
        ink_strokes = list(layout_strokes(page)) if page.composed else []
        for symbol in page.shapes:
            if any(
                not 9 <= x <= page.width - 9 or not 35 <= y <= page.height - 9
                for segment in symbol.bounds_for_layout()
                for x, y in segment
            ):
                raise ValueError(
                    f"PRINT_SYMBOL_OUTSIDE_PROFILE {page.ordinal} {symbol.identity}"
                )
        for label in page.labels:
            width = measure(label.text, label.size, label.width, page.font)
            box = (
                label.x,
                label.y - label.size * 0.32,
                label.x + width,
                label.y + label.size,
            )
            if (
                label.size < 2.5
                or box[0] < 9
                or box[1] < 9
                or box[2] > page.width - 9
                or box[3] > page.height - 9
            ):
                raise ValueError(
                    f"PRINT_LABEL_OUTSIDE_PROFILE {page.ordinal} {label.text}"
                )
            for text, other in boxes:
                if (
                    min(box[2], other[2]) - max(box[0], other[0]) > 0.2
                    and min(box[3], other[3]) - max(box[1], other[1]) > 0.2
                ):
                    raise ValueError(
                        f"PRINT_LABEL_OVERLAP {page.ordinal} {text} | {label.text}"
                    )
            if page.composed and label.x >= 17 and label.y >= 40:
                ink = label.x, label.y - 0.5, label.x + width, label.y + label.size
                if any(stroke_hits_box(stroke, ink) for stroke in ink_strokes):
                    raise ValueError(
                        f"PRINT_LABEL_INTERSECTS_SCHEMATIC {page.ordinal} {label.text}"
                    )
            boxes.append((label.text, box))
            if label.target_page is not None:
                anchor = (page.ordinal, label.reference_xy)
                target = (label.target_page, label.target_xy)
                edges.add((anchor, target, label.text.split(" ", 1)[0]))
    if any((target, anchor, role) not in edges for anchor, target, role in edges):
        raise ValueError("PRINT_REFERENCE_NOT_RECIPROCAL")


def conductor_paths(page: Page) -> None:
    """Each wire ID denotes one connected, unbranched plotted conductor."""
    paths = {}
    for stroke in page.strokes:
        if stroke.kind in {"wire", "link"}:
            paths.setdefault(stroke.identity, []).append((stroke.a, stroke.b))
    for wire, strokes in paths.items():
        neighbors = {}
        for a, b in strokes:
            neighbors.setdefault(a, set()).add(b)
            neighbors.setdefault(b, set()).add(a)
        ends = [point for point, adjacent in neighbors.items() if len(adjacent) == 1]
        if len(ends) != 2 or any(len(adjacent) > 2 for adjacent in neighbors.values()):
            raise ValueError(f"CONDUCTOR_NOT_A_PATH {page.ordinal} {wire}")
        visited = set()
        point = ends[0]
        while point not in visited:
            visited.add(point)
            unvisited = neighbors[point] - visited
            if not unvisited:
                break
            point = unvisited.pop()
        if visited != neighbors.keys() or len(strokes) != len(visited) - 1:
            raise ValueError(f"CONDUCTOR_NOT_CONTINUOUS {page.ordinal} {wire}")


def inspect_outputs(folder: Path, project: Project) -> dict:
    results = {}
    canonical = {w.id: (w.net, frozenset((w.a, w.b))) for w in project.wires}
    for view in VIEWS:
        planned = make_scene(project, view)
        inspect_layout(planned)
        sub = folder / view
        observed = {}
        for page in planned:
            conductor_paths(page)
            for line in page.strokes:
                if line.kind not in {"wire", "link"}:
                    continue
                identity = (page.ordinal, frozenset((line.start, line.end)))
                if observed.setdefault(line.identity, identity) != identity:
                    raise ValueError(f"CONDUCTOR_SPLIT_OR_REIDENTIFIED {line.identity}")
        if {key: ends for key, (_, ends) in observed.items()} != {
            key: ends for key, (_, ends) in canonical.items()
        }:
            raise ValueError(f"CANONICAL_ENDPOINT_COVERAGE_MISMATCH {view}")
        actual = sorted(x.name for x in sub.iterdir() if x.suffix == ".dxf")
        if actual != sorted(f"sheet-{page.ordinal:04}.dxf" for page in planned):
            raise ValueError(f"DXF_PAGE_COUNT_MISMATCH {view}")
        plotted_ports = {port for (_, ends) in observed.values() for port in ends}
        if any(not c.spare and c.port not in plotted_ports for c in project.channels):
            raise ValueError(f"ACTIVE_IO_DRAWING_COVERAGE_MISMATCH {view}")
        counts = [
            inspect_dxf(sub / f"sheet-{page.ordinal:04}.dxf", page) for page in planned
        ]
        count = len(set().union(*(w for w, _ in counts)))
        links = len(set().union(*(v for _, v in counts)))
        expected_links = sum(w.medium == "cable_link" for w in project.wires)
        if links != expected_links or count + links != len(project.wires):
            raise ValueError(f"WIRE_OR_LINK_COVERAGE_MISMATCH {view}")
        by_sheet = [
            digest(
                json_bytes(
                    {
                        "strokes": [
                            vars(line) for line in page.strokes if line.kind != "frame"
                        ],
                        "ports": page.marks,
                        "shapes": [shape_payload(shape) for shape in page.shapes],
                    }
                )
            )
            for page in planned
        ]
        # inspect_dxf has matched every label, including insertion and font.
        # inspect_pdf checks every planned text on its actual page. Separately
        # detect truncation or omission of a required title-block identity.
        pdf_links = inspect_pdf(sub / "drawing.pdf", planned)
        identity_errors = []
        for page in planned:
            expected = Counter(
                [
                    project.document,
                    str(project.revision),
                    project.issue_date.isoformat(),
                    f"{page.ordinal:02d}/{len(planned):02d}",
                    page.family.upper(),
                ]
            )
            title = Counter(label.text for label in page.labels if label.y < 39)
            if expected - title:
                identity_errors.append(page.ordinal)
        results[view] = {
            "pages": len(planned),
            "functional_pages": sum(page.composed for page in planned),
            "geometry_sha256": digest(json_bytes(by_sheet)),
            "sheet_geometry_sha256": by_sheet,
            "wires": count,
            "network_links": links,
            "pdf_links": pdf_links,
            "identity_errors": identity_errors,
            "scene_sha256": digest(json_bytes(snapshot(planned))),
        }
    for name, expected in list_rows(project).items():
        actual = json.loads((folder / "lists" / f"{name}.json").read_bytes())
        if actual != expected:
            raise ValueError(f"SCHEDULE_MODEL_MISMATCH {name}")
        with (folder / "lists" / f"{name}.csv").open(
            newline="", encoding="utf-8-sig"
        ) as f:
            csv_rows = list(csv.DictReader(f))
        csv_expected = [
            {k: "" if v is None else str(csv_cell(v)) for k, v in row.items()}
            for row in expected
        ]
        if csv_rows != csv_expected:
            raise ValueError(f"SCHEDULE_CSV_MISMATCH {name}")
    return results


def verify(workspace: Workspace, project_id: str, build_id: str) -> dict:
    folder = workspace.build_path(project_id, build_id)
    files = {}
    for path in sorted(folder.rglob("*")):
        safe = workspace.inside(
            "projects", project_id, "builds", build_id, *path.relative_to(folder).parts
        )
        if safe.is_file() and safe != folder / "manifest.json":
            files[safe.relative_to(folder).as_posix()] = file_digest(safe)
    manifest_path = workspace.inside(
        "projects", project_id, "builds", build_id, "manifest.json"
    )
    manifest = json.loads(manifest_path.read_bytes())
    if (
        manifest.get("schema_version") != "panodraw.review-manifest/v1"
        or manifest.get("project_id") != project_id
        or manifest.get("status") != "REVIEW_DRAFT"
        or manifest.get("construction_release") is not False
        or files != manifest.get("artifacts")
    ):
        raise ValueError("ARTIFACT_MANIFEST_MISMATCH")
    if manifest.get("engine") != engine_binding():
        raise ValueError("ENGINE_VERSION_UNAVAILABLE_FOR_VERIFICATION")
    payload = (folder / "model.json").read_bytes()
    project = decode_project(payload)
    sha = digest(payload)
    if (
        sha != manifest["model_sha256"]
        or project.id != project_id
        or project.revision != manifest.get("revision")
    ):
        raise ValueError("BUILD_MODEL_MISMATCH")
    current, current_sha = workspace.read(project_id)
    if sha not in {d for _, d in workspace.history(current, current_sha)}:
        raise ValueError("BUILD_REVISION_NOT_IN_PROJECT_HISTORY")
    results = inspect_outputs(folder, project)
    if results != manifest.get("profiles"):
        raise ValueError("MANIFEST_READBACK_MISMATCH")
    return dict(
        status="PASS",
        build_id=build_id,
        model_sha256=sha,
        current=sha == current_sha,
        construction_release=False,
        profiles=results,
        manifest_sha256=file_digest(manifest_path),
    )
