"""Read a plotted multi-line installation without importing the layout compiler.

The inputs to this check are the canonical graph and exported files. A matching
hash, re-rendered drawing or a successful model-only trace is insufficient.
"""

import csv
import json
import math
import re
from collections import Counter, defaultdict
from itertools import pairwise

import ezdxf
from pypdf import PdfReader
from pypdf.generic import ContentStream

from .captions import format_caption
from .typography import TECHNICAL_FONT, drawing_font

MM = 72 / 25.4
TOL = 0.02
XREF = re.compile(r"(?:[RD] /\d+\.[A-E]\d+|W /\d+\.[A-E]\d+(?: .+)?)")


def _check(ok, message):
    if not ok:
        raise ValueError("PLOT_AUDIT_" + message)


def _xy(v):
    return float(v[0]), float(v[1])


def _tags(e, app):
    _check(e.has_xdata(app), "MISSING_BINDING")
    values = tuple(x.value for x in e.get_xdata(app) if x.code == 1000)
    _check(len(values) == 3, "INVALID_BINDING")
    return values


def _near(a, b, tol=TOL):
    return math.dist(a, b) <= tol


def _on_segment(point, line):
    (ax, ay), (bx, by) = line
    dx, dy = bx - ax, by - ay
    t = ((point[0] - ax) * dx + (point[1] - ay) * dy) / max(1e-15, dx * dx + dy * dy)
    t = max(0, min(1, t))
    return _near(point, (ax + t * dx, ay + t * dy), 0.001)


def _visible(doc, e):
    layer = doc.layers.get(e.dxf.layer)
    return (
        not layer.is_off()
        and not layer.is_frozen()
        and layer.dxf.get("plot", 1)
        and not e.dxf.get("invisible", 0)
        and e.transparency <= 0.75
        and layer.transparency <= 0.75
    )


def _read_pdf(reader, page):
    labels = defaultdict(list)

    def capture(text, cm, tm, font, size):
        if text.strip():
            x, y = tm[4:6]
            labels[text.strip()].append(
                (
                    (cm[0] * x + cm[2] * y + cm[4]) / MM,
                    (cm[1] * x + cm[3] * y + cm[5]) / MM,
                )
            )

    page.extract_text(visitor_text=capture)
    lines = []
    depth = 0
    ops = ContentStream(page.get_contents(), reader).operations
    for i, (args, op) in enumerate(ops):
        if op == b"q":
            depth += 1
        elif op == b"Q":
            depth -= 1
        # Conductors are direct strokes in page space. Transformed strokes
        # inside symbol blocks must never substitute for a missing wire.
        elif (
            depth == 0
            and op == b"l"
            and 0 < i < len(ops) - 1
            and ops[i - 1][1] == b"m"
            and ops[i + 1][1] == b"S"
        ):
            lines.append(tuple(float(v) / MM for v in (*ops[i - 1][0], *args)))
    return labels, lines


def _read_links(reader, page, page_numbers, labels, profile):
    found = []
    keys = [(key, pt) for key in labels if XREF.fullmatch(key) for pt in labels[key]]
    groups = defaultdict(list)
    for key, _ in keys:
        if key.startswith("W "):
            _, zone, *suffix = key.split(" ", 2)
            groups[zone.split(".")[0]].append(suffix[0] if suffix else "")
    for zone, names in groups.items():
        _check(
            len(names) == 1 or (all(names) and len(set(names)) == len(names)),
            f"AMBIGUOUS_XREF {zone}",
        )
    for item in page.get("/Annots", []):
        ann = item.get_object()
        if ann.get("/Subtype") != "/Link":
            continue
        dest = ann.get("/Dest")
        _check(dest and len(dest) == 5 and str(dest[1]) == "/XYZ", "XREF_DESTINATION")
        target = page_numbers.get(dest[0].idnum)
        _check(target, "XREF_SHEET")
        dest_page = reader.pages[target - 1]
        x, y = float(dest[2]) / MM, (float(dest[3]) - 36) / MM
        width, height = (
            float(dest_page.mediabox.width) / MM,
            float(dest_page.mediabox.height) / MM,
        )
        _check(9 < x < width - 9 and 18 < y < height - 18, "XREF_BORDER")
        cols = profile.columns
        col = min(cols - 1, int((x - 9) * cols / (width - 18))) + profile.column_origin
        row = max(0, min(4, int((height - 21 - y) * 5 / (height - 60))))
        a, b, c, d = (float(n) / MM for n in ann["/Rect"])
        hits = [
            (key, pt)
            for key, pt in keys
            if a - TOL <= pt[0] <= c + TOL and b - TOL <= pt[1] <= d + TOL
        ]
        _check(len(hits) == 1, "XREF_LABEL")
        key, pt = hits[0]
        keys.remove((key, pt))
        _check(
            key.split(" ", 2)[1] == f"/{target}.{chr(65 + row)}{col}",
            f"XREF_ZONE {key}",
        )
        found.append((key[0], target, (x, y)))
    _check(not keys, "XREF_MISSING_LINK")
    return found


def _index_shapes(doc):
    segments = defaultdict(list)
    terminals = []
    for ref in doc.modelspace().query("INSERT"):
        _check(_visible(doc, ref), "HIDDEN_BLOCK")
        symbol, identity, role = _tags(ref, "PANODRAW_SYMBOL")
        if role in {"mechanical", "contact-image", "function", "earth"}:
            continue
        if role == "terminal":
            terminals.append((identity, _xy(ref.dxf.insert)))
        # Namespace the block owner: a port, path and device may share an id.
        if symbol in {"potential", "potential-rail"}:
            kind = "port"
        elif symbol == "port-bank" or role in {"motor", "inline-load"}:
            kind = "device"
        elif role == "terminal":
            kind = "terminal"
        else:
            kind = "path"
        for e in ref.virtual_entities():
            if not _visible(doc, e) or e.dxf.get("linetype", "") == "PD_MECHANICAL":
                continue
            if e.dxftype() == "LINE":
                segments[kind, identity].append((_xy(e.dxf.start), _xy(e.dxf.end)))
            elif e.dxftype() == "LWPOLYLINE":
                parts = list(e.get_points("xy"))
                if e.closed:
                    parts.append(parts[0])
                segments[kind, identity].extend(pairwise(parts))
    return segments, terminals


def _check_terminal_labels(terminals, names, labels):
    """Require the actual strip and position beside each printed symbol."""
    for key, (x, y) in terminals:
        _check(key in names, f"UNKNOWN_TERMINAL {key}")
        tag, position = names[key]
        combined = any(
            0.5 <= px - x <= 10.5 and abs(py - y) <= 1.5
            for px, py in labels.get(f"{tag}:{position}", ())
        )
        split = any(
            0.5 <= px - x <= 3
            and 0 < py - y <= 2
            and any(
                abs(px - qx) < TOL and 2.5 <= y - qy <= 4.5
                for qx, qy in labels.get(position, ())
            )
            for px, py in labels.get(tag, ())
        )
        _check(combined or split, f"TERMINAL_LABEL {key}")


def _reachable(graph, roots):
    pending = list(roots)
    visited = set()
    while pending:
        key = pending.pop()
        if key not in visited:
            visited.add(key)
            pending.extend(graph.get(key, ()))
    return visited


def _table(folder, name):
    base = folder / "lists" / name
    rows = json.loads(base.with_suffix(".json").read_bytes())
    with base.with_suffix(".csv").open(encoding="utf-8-sig", newline="") as fh:
        plain = list(csv.DictReader(fh))
    _check(len(rows) == len(plain), f"ROW_COUNT {name}")
    for row, cell in zip(rows, plain, strict=True):
        for k, v in row.items():
            expected = "" if v is None else str(v)
            if expected.lstrip().startswith(("=", "+", "-", "@")):
                expected = "'" + expected
            _check(cell.get(k) == expected, f"CSV_CELL {name} {k}")
    result = {r["id"]: r for r in rows}
    _check(len(result) == len(rows), f"DUPLICATE_ROW {name}")
    return result


def _verify_tables(folder, p, wires, terminal_edges):
    tables = {
        key: _table(folder, key)
        for key in (
            "wires",
            "terminals",
            "cores",
            "cables",
            "io",
            "bom",
            "network",
            "module_bus",
        )
    }
    bom = [d for d in p.devices if d.kind != "boundary"]
    for name, items in (
        ("terminals", p.terminals),
        ("cores", p.cores),
        ("cables", p.cables),
        ("io", p.channels),
        ("bom", bom),
        ("network", p.network_segments),
    ):
        _check(set(tables[name]) == {obj.id for obj in items}, f"TABLE_KEYS {name}")
    _check(
        set(tables["wires"])
        == {k for k, w in wires.items() if w.medium == "conductor"},
        "WIRE_LIST",
    )
    ports = {v.id: v for v in p.ports}
    devices = {v.id: v for v in p.devices}
    strips = {v.id: v for v in p.strips}
    expected_order = [
        (bus.id, i, k, devices[k].tag, devices[k].enclosure, bus.interface, bus.source)
        for bus in sorted(
            p.declarations.module_buses + p.imported.module_buses, key=lambda b: b.id
        )
        for i, k in enumerate(bus.devices, 1)
    ]
    printed_order = [
        (
            r["bus"],
            r["position"],
            r["device"],
            r["tag"],
            r["enclosure"],
            r["interface"],
            r["source"],
        )
        for r in tables["module_bus"].values()
    ]
    _check(expected_order == printed_order, "MODULE_BUS_ORDER")
    terminal_names = {}
    for t in p.terminals:
        for pin, side in ((t.inner, "IN"), (t.outer, "OUT")):
            strip = strips[t.strip]
            terminal_names[pin] = f"{strip.enclosure}/{strip.tag}:{t.position}:{side}"

    def tag(pin):
        port = ports[pin]
        dev = devices[port.device]
        return terminal_names.get(
            pin, f"{dev.enclosure}/{dev.tag}:{port.physical_pin or port.label}"
        )

    device_tags = {
        ports[t.inner].device: f"{strips[t.strip].tag}:{t.position}"
        for t in p.terminals
    }
    for d in bom:
        row = tables["bom"][d.id]
        _check(
            row["kind"] == d.kind
            and row["enclosure"] == d.enclosure
            and row["quantity"] == 1
            and row["tag"] == device_tags.get(d.id, d.tag)
            and all(
                row[key] == getattr(d, key)
                for key in ("model", "manufacturer", "description")
            ),
            f"BOM_ROW {d.id}",
        )
    cores = {w.core: w.id for w in wires.values() if w.core}
    by_cable = defaultdict(list)
    cable_parts = defaultdict(list)
    for k in sorted(wires):
        if wires[k].cable:
            by_cable[wires[k].cable].append(k)

    def expected_status(ids):
        if not ids:
            return "OPEN"
        pending = set(ids) & p.proposed_wires
        if not pending:
            return "CONNECTED"
        return "PROPOSED" if pending == set(ids) else "MIXED"

    for c in p.cores:
        r = tables["cores"][c.id]
        cable_parts[c.cable].append(c.id)
        w = wires.get(cores.get(c.id))
        assignment = "SPARE" if c.spare else "UNASSIGNED"
        if w:
            assignment = "PROPOSED" if w.id in p.proposed_wires else "ASSIGNED"
        _check(
            (r["from_tag"], r["to_tag"], r["number"], r["cable_tag"], r["status"])
            == (
                tag(w.a) if w else None,
                tag(w.b) if w else None,
                w.number if w else None,
                tables["cables"][c.cable]["tag"],
                assignment,
            ),
            f"CORE_TRACE {c.id}",
        )
        _check(
            (r["wire"], r["cable"], r["label"], r["spare"])
            == (cores.get(c.id), c.cable, c.label, c.spare),
            f"CORE_ROW {c.id}",
        )
    for cable in p.cables:
        _check(tables["cables"][cable.id]["tag"] == cable.tag, f"CABLE_ROW {cable.id}")
        row = tables["cables"][cable.id]
        keys = by_cable[cable.id]
        parts = sorted(cable_parts[cable.id])
        _check(
            row["core_ids"].split() == parts
            and row["spare_core_ids"].split()
            == [k for k in parts if tables["cores"][k]["spare"]]
            and row["unassigned_core_ids"].split()
            == [k for k in parts if k not in cores and not tables["cores"][k]["spare"]]
            and row["wire_ids"].split()
            == [k for k in keys if wires[k].medium == "conductor"]
            and row["link_ids"].split()
            == [k for k in keys if wires[k].medium == "cable_link"]
            and row["from_tags"] == " | ".join(tag(wires[k].a) for k in keys)
            and row["to_tags"] == " | ".join(tag(wires[k].b) for k in keys)
            and row["status"] == expected_status(keys),
            f"CABLE_TRACE {cable.id}",
        )
    by_pin = defaultdict(set)
    for k, row in tables["wires"].items():
        w = wires[k]
        _check(
            all(
                getattr(w, field) == row.get(field)
                for field in ("a", "b", "number", "net", "cable", "core", "function")
            ),
            f"WIRE_ROW {k}",
        )
        _check(
            (row["from_tag"], row["to_tag"]) == (tag(w.a), tag(w.b)),
            f"WIRE_DESTINATION {k}",
        )
        for pin in (w.a, w.b):
            by_pin[pin].add(k)
    terminal_map = {t.id: t for t in p.terminals}
    potential_names = {v.id: v.label for v in p.potentials}
    potentials = {v.id: potential_names[v.potential] for v in p.nets}
    for k, row in tables["wires"].items():
        w = wires[k]
        _check(
            (row["potential"], row["cable_tag"], row["core_label"])
            == (
                potentials[w.net],
                tables["cables"][w.cable]["tag"] if w.cable else None,
                tables["cores"][w.core]["label"] if w.core else None,
            ),
            f"WIRE_TRACE {k}",
        )
    for key, (a, b) in terminal_edges.items():
        r = tables["terminals"][key]
        t = terminal_map[key]
        _check(
            (r["strip"], r["strip_tag"], r["position"])
            == (t.strip, strips[t.strip].tag, t.position),
            f"TERMINAL_ROW {key}",
        )
        for side, pin in (("inner", a), ("outer", b)):
            leads = r[side + "_id"].split(" | ") if r[side + "_id"] else []
            _check(
                r[side] == pin
                and r[side + "_tag"] == tag(pin)
                and len(leads) == len(by_pin[pin])
                and set(leads) == by_pin[pin],
                f"TERMINAL_SIDE {key}",
            )
            _check(
                r[side + "_count"] == len(by_pin[pin])
                and r[side + "_status"] == expected_status(by_pin[pin]),
                f"TERMINAL_STATE {key}",
            )
            fields = ("target", "number", "cable", "core", "potential")
            values = {name: [] for name in fields}
            for lead in leads:
                wire = wires[lead]
                values["target"].append(tag(wire.b if pin == wire.a else wire.a))
                values["number"].append(wire.number or "-")
                values["cable"].append(
                    tables["cables"][wire.cable]["tag"] if wire.cable else "-"
                )
                values["core"].append(
                    tables["cores"][wire.core]["label"] if wire.core else "-"
                )
                values["potential"].append(potentials[wire.net])
            for name, cells in values.items():
                _check(
                    r[side + "_" + name] == " | ".join(cells),
                    f"TERMINAL_{name.upper()} {key}",
                )
    # Independently walk conductors and feedthroughs, leaving the declared
    # terminal's own internal bridge out of each PLC trace.
    through = {}
    for t in p.terminals:
        through[t.inner], through[t.outer] = t.outer, t.inner

    def from_channel(port, term, confirmed=False):
        todo = [port]
        visited = set()
        while todo:
            at = todo.pop()
            if at in visited:
                continue
            visited.add(at)
            if at in through and at not in (term.inner, term.outer):
                todo.append(through[at])
            for k in by_pin[at]:
                if not confirmed or k not in p.proposed_wires:
                    todo.extend((wires[k].a, wires[k].b))
        return visited

    for c in p.channels:
        row = tables["io"][c.id]
        term = terminal_map.get(c.terminal)
        local = by_pin[c.port]
        reachable = from_channel(c.port, term) if term else set()
        broken = bool(
            term and local and (term.inner not in reachable or term.outer in reachable)
        )
        remote = by_pin[term.outer] if term and local and not broken else set()
        term_name = None
        if term:
            strip = strips[term.strip]
            term_name = f"{strip.enclosure}/{strip.tag}:{term.position}"
        contacts = row["outer_wire_ids"].split() if term else row["wire_ids"].split()
        ref = term.outer if term else c.port
        state = (
            "SPARE"
            if c.spare
            else "OPEN"
            if not local or (term and not remote)
            else expected_status(local | remote)
        )
        if broken and not c.spare:
            state = "INVALID_TERMINAL_PATH"
        if (
            state == "CONNECTED"
            and term
            and p.proposed_wires
            and term.inner not in from_channel(c.port, term, True)
        ):
            state = "PROPOSED"
        _check(
            sorted(row["wire_ids"].split()) == sorted(local)
            and sorted(row["outer_wire_ids"].split()) == sorted(remote)
            and row["terminal_tag"] == term_name
            and row["terminal"] == c.terminal
            and row["address_source"] == c.address_source
            and row["status"] == state
            and row["targets"]
            == " | ".join(
                tag(wires[k].b if wires[k].a == ref else wires[k].a) for k in contacts
            ),
            f"IO_TRACE {c.id}",
        )
        _check(
            (row["endpoint"], row["name"], row["spare"])
            == (tag(c.port), c.name, c.spare),
            f"CHANNEL_NAME {c.id}",
        )
        _check(
            (row["port"], row["direction"], row["address"])
            == (c.port, c.direction, c.address),
            f"IO_ROW {c.id}",
        )
    for segment in p.network_segments:
        row = tables["network"][segment.id]
        pairs = [f"{tag(wires[key].a)} > {tag(wires[key].b)}" for key in segment.wires]
        _check(
            row["connections"] == "; ".join(pairs) and row["cable"] == segment.cable,
            f"LINK_TARGET {segment.id}",
        )
        _check(
            row["wire_ids"].split() == segment.wires
            and row["protocol"] == segment.protocol,
            f"NETWORK_ROW {segment.id}",
        )
    return {k: len(v) for k, v in tables.items()}


def _rail_connected(points, lines):
    if len(points) < 2:
        return True
    graph = defaultdict(set)

    def coord(pt):
        return tuple(round(v, 4) for v in pt)

    for a, b in lines:
        graph[coord(a)].add(coord(b))
        graph[coord(b)].add(coord(a))
    return {coord(pt) for pt in points} <= _reachable(graph, [coord(points[0])])


def _audit_navigation(
    folder, technical_count, terminals, locations, strips, *, book=None
):
    """Follow actual PDF destinations from DXF terminal coordinates and back."""
    if book is None:
        book = PdfReader(folder / "project.pdf")
    plan_file = folder / "lists" / "terminal-plan.pdf"
    count = len(PdfReader(plan_file).pages) if plan_file.exists() else 0
    plan_pages = range(technical_count + 1, technical_count + 1 + count)
    ids = {page.indirect_reference.idnum: n for n, page in enumerate(book.pages, 1)}
    links = defaultdict(list)
    tables = {}
    for n, page in enumerate(book.pages, 1):
        if n > technical_count:
            tables[n] = _read_pdf(book, page)[0]
        for item in page.get("/Annots", []):
            ann = item.get_object()
            if ann.get("/Subtype") != "/Link":
                continue
            dst = ann.get("/Dest")
            _check(dst and len(dst) == 5 and str(dst[1]) == "/XYZ", "BOOK_DESTINATION")
            a, b, c, d = (float(v) / MM for v in ann["/Rect"])
            links[n].append(
                (
                    (a, b, c, d),
                    ids.get(dst[0].idnum),
                    (float(dst[2]) / MM, (float(dst[3]) - 36) / MM),
                )
            )

    def follow(n, pt):
        for (a, b, c, d), to, end in links[n]:
            if a - TOL <= pt[0] <= c + TOL and b - TOL <= pt[1] <= d + TOL:
                yield to, end

    # A visible sheet address in a terminal, wire, core or I/O row must
    # open the printed circuit, including an outlet on a remote sheet.
    for n, cells in tables.items():
        if n in plan_pages:
            columns = (14, 390)
        elif {"WIRE SCHEDULE", "TEL VE BAĞLANTI LİSTESİ"} & cells.keys():
            columns = (384,)
        elif {"CABLE AND CORE PLAN", "KABLO VE DAMAR PLANI"} & cells.keys():
            columns = (386,)
        elif {"INPUTS AND OUTPUTS", "GİRİŞ VE ÇIKIŞLAR"} & cells.keys():
            columns = (388,)
        elif {"HABERLEŞME", "NETWORK"} & cells.keys():
            columns = (369,)
        else:
            continue
        for value, points in cells.items():
            if not re.fullmatch(r"/[0-9]+", value):
                continue
            for pt in points:
                if not any(abs(pt[0] - x) < TOL for x in columns):
                    continue
                dests = [dst for dst, _ in follow(n, pt)]
                _check(
                    dests == [int(value[1:])] and 1 <= dests[0] <= technical_count,
                    f"BOOK_SHEET_LINK {n} {value}",
                )
    used = set()
    for t in terminals:
        if t.id not in locations:
            continue
        n, origin = locations[t.id]
        targets = set(follow(n, origin))
        _check(len(targets) == 1, f"BOOK_FORWARD {t.id}")
        target, xy = targets.pop()
        _check(target in tables and (target, xy) not in used, f"BOOK_TARGET {t.id}")
        used.add((target, xy))
        strip = strips[t.strip]
        label = f"{strip.tag}:{t.position}"
        cells = tables[target]
        _check(
            any(_near(pt, (232, 280)) for pt in cells.get(strip.enclosure, ())),
            f"BOOK_ENCLOSURE {t.id}",
        )
        _check(any(_near(pt, xy) for pt in cells.get(label, ())), f"BOOK_ROW {t.id}")
        reverse = list(follow(target, xy))
        _check(
            len(reverse) == 1 and reverse[0][0] == n and _near(reverse[0][1], origin),
            f"BOOK_RETURN {t.id}",
        )
    return len(used)


def _audit_titles(p, sheets, drawing, book):
    """Reconstruct names from plotted wire owners, without using the scene."""
    names = {fn.id: fn.title for fn in p.functions}
    groups = [tuple(dict.fromkeys(names[k] for k in keys)) for keys, _, _ in sheets]
    titles = [" · ".join(group) for group in groups]
    totals = Counter(titles)
    seen = Counter()
    outlines = [(reader, reader.outline) for reader in (drawing, book)]
    x = p.profile.paper_mm[0] - 144
    for n, (parts, title, (_, labels, pdf_text)) in enumerate(
        zip(groups, titles, sheets, strict=True), 1
    ):
        _check(parts, f"MISSING_FUNCTION {n}")
        seen[title] += 1
        suffix = f" ({seen[title]}/{totals[title]})" if totals[title] > 1 else ""
        for reader, entries in outlines:
            _check(
                len(entries) >= n
                and getattr(entries[n - 1], "title", None) == f"{n}. {title}{suffix}"
                and reader.get_destination_page_number(entries[n - 1]) == n - 1,
                f"BOOKMARK {n}",
            )
        with drawing_font(TECHNICAL_FONT):
            lines = format_caption(parts, suffix).lines
        rows = [43.5] if len(lines) == 1 else [45.8, 41.25]
        for text in (labels, pdf_text, _read_pdf(book, book.pages[n - 1])[0]):
            cell = [
                (value, pt)
                for value, points in text.items()
                for pt in points
                if abs(pt[0] - x) < TOL and 41 < pt[1] < 49
            ]
            _check(
                len(cell) == len(lines)
                and all(
                    any(value == line and _near(pt, (x, y)) for value, pt in cell)
                    for y, line in zip(rows, lines, strict=True)
                ),
                f"CAPTION {n}",
            )
            for y, key in [(51.2, p.title), (30.7, p.document)]:
                _check(
                    any(_near(pt, (x, y)) for pt in text.get(key, ())), f"DOCUMENT {n}"
                )


def audit_plots(folder, p):
    """Match the connection graph to visible physical geometry and file contents."""
    if getattr(p, "coupling", None) is None:
        return {"status": "NOT_RUN", "reason": "legacy or manually composed sheets"}
    ports = {r.id: r for r in p.ports}
    devices = {r.id: r for r in p.devices}
    expected = {r.id: r for r in p.wires}
    owners = {
        end: ("terminal", t.id) for t in p.terminals for end in (t.inner, t.outer)
    }
    owners.update({end: ("path", a.id) for a in p.device_paths for end in (a.a, a.b)})
    strip_tags = {s.id: s.tag for s in p.strips}
    terminal_names = {t.id: (strip_tags[t.strip], t.position) for t in p.terminals}
    printed = Counter()
    locations = {}
    open_marks = {}
    observed = {}
    connections = defaultdict(lambda: defaultdict(list))
    links = defaultdict(list)
    root = folder / "TECHNICAL"
    pdf = PdfReader(root / "drawing.pdf")
    book = PdfReader(folder / "project.pdf")
    sheets = []
    page_numbers = {
        page.indirect_reference.idnum: n for n, page in enumerate(pdf.pages, 1)
    }
    _check(len(pdf.pages) == len(list(root.glob("sheet-*.dxf"))), "SHEET_COUNT")
    for n, page in enumerate(pdf.pages, 1):
        pdf_text, lines = _read_pdf(pdf, page)
        doc = ezdxf.readfile(root / f"sheet-{n:04}.dxf")
        blocks, terminals = _index_shapes(doc)
        printed.update(key for key, point in terminals)
        locations.update({key: (n, point) for key, point in terminals})
        labels = defaultdict(list)
        for e in doc.modelspace().query("TEXT"):
            point = _xy(e.dxf.insert)
            name = e.dxf.text
            _check(
                _visible(doc, e) and any(_near(point, pt) for pt in pdf_text[name]),
                f"PDF_LABEL {n} {name}",
            )
            labels[name].append(point)
        for kind, key in blocks:
            if kind != "port":
                continue
            owner = owners.get(key)
            if owner is not None and owner in blocks:
                continue
            pin = ports[key]
            source_name = f"{devices[pin.device].tag}:{pin.physical_pin or pin.label}"
            _check(labels.get(source_name), f"SOURCE_LABEL {n} {key}")
        links[n] = _read_links(pdf, page, page_numbers, labels, p.profile)
        shared = defaultdict(list)
        functions = {}
        for e in doc.modelspace().query("LINE"):
            layer = e.dxf.layer
            if layer not in ("PD_WIRES", "PD_LINKS"):
                continue
            k, a, b = _tags(e, "PANODRAW")
            _check(
                k in expected and k not in observed and _visible(doc, e), f"WIRE_ID {k}"
            )
            wire = expected[k]
            functions[wire.function] = None
            _check(
                (a, b) == (wire.a, wire.b)
                and (wire.medium == "conductor") == (layer == "PD_WIRES"),
                f"WIRE_ENDPOINTS {k}",
            )
            start, end = _xy(e.dxf.start), _xy(e.dxf.end)
            _check(
                not _near(start, end) and (start[0] == end[0] or start[1] == end[1]),
                f"WIRE_LENGTH {k}",
            )
            ix = next(
                (i for i, line in enumerate(lines) if _near(line, (*start, *end))), None
            )
            _check(ix is not None, f"PDF_STROKE {k}")
            lines.pop(ix)
            if wire.number:
                middle = ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2)
                _check(
                    any(
                        _near(pt, middle, max(4.5, 2.0 * len(wire.number) + 2))
                        for pt in labels[wire.number]
                    ),
                    f"WIRE_NUMBER {k}",
                )
            for pin, point in ((a, start), (b, end)):
                keys = [owners.get(pin, ("device", ports[pin].device)), ("port", pin)]
                _check(
                    any(
                        _on_segment(point, s)
                        for key in keys
                        for s in blocks.get(key, ())
                    ),
                    f"DETACHED {n} {k} {pin}",
                )
                connections[pin][n].append(point)
                shared[pin].append(point)
            observed[k] = wire
        sheets.append((tuple(functions), labels, pdf_text))
        for pin, points in shared.items():
            rail = blocks.get(("port", pin), ())
            # A feeder with one local tap and remote outlets still has to
            # touch the real terminal here. Include that anchor in the trace.
            traced = list(points)
            if rail and pin in owners and blocks.get(owners[pin]):
                anchors = [
                    point
                    for line in rail
                    for point in line
                    if any(_on_segment(point, s) for s in blocks[owners[pin]])
                ]
                _check(anchors, f"DETACHED_RAIL {pin}")
                traced.extend(anchors)
            if len(set(traced)) > 1:
                _check(_rail_connected(traced, rail), f"DISJOINT_RAIL {pin}")
        _check_terminal_labels(terminals, terminal_names, labels)
        open_marks[n] = labels.get("AÇIK" if p.profile.language == "tr" else "OPEN", ())
    _check(observed.keys() == expected.keys(), "WIRE_COVERAGE")
    _audit_titles(p, sheets, pdf, book)
    for n, refs in links.items():
        for role, target, _ in refs:
            _check(
                any(back == n and r == role for r, back, _ in links[target]),
                f"RETURN_LINK {n} {target}",
            )
    terminal_edges = {}
    wired = {pin for wire in expected.values() for pin in (wire.a, wire.b)}
    for t in p.terminals:
        sides = {t.inner, t.outer} & wired
        if not sides:
            continue
        _check(printed[t.id] == 1, f"TERMINAL {t.id}")
        sheet, (x, y) = locations[t.id]
        _check(all(sheet in connections[pin] for pin in sides), f"TERMINAL {t.id}")
        if len(sides) == 1:
            # The visible open-side label must be opposite the real wire end.
            tips = connections[next(iter(sides))][sheet]
            _check(
                any(
                    0 < px - x <= 3
                    and 4 <= abs(py - y) <= 8
                    and all((ty - y) * (py - y) < 0 for _, ty in tips)
                    for px, py in open_marks[sheet]
                ),
                f"TERMINAL_OPEN_MARK {t.id}",
            )
        terminal_edges[t.id] = (t.inner, t.outer)
    rows = _verify_tables(folder, p, observed, terminal_edges)
    round_trips = _audit_navigation(
        folder,
        len(pdf.pages),
        p.terminals,
        locations,
        {s.id: s for s in p.strips},
        book=book,
    )
    pe = {pin for pin, port in ports.items() if port.role == "pe"}
    origins = {
        k
        for k in pe
        if ports[k].pe_origin
        and devices[ports[k].device].kind in {"boundary", "supply"}
    }
    graph = defaultdict(set)

    def bind(a, b):
        if a in pe and b in pe:
            graph[a].add(b)
            graph[b].add(a)

    for a, b in terminal_edges.values():
        bind(a, b)
    potentials = {x.id: x.role for x in p.potentials}
    nets = {x.id: potentials[x.potential] for x in p.nets}
    for wire in observed.values():
        if (
            wire.id not in p.proposed_wires
            and wire.medium == "conductor"
            and nets[wire.net] == "pe"
        ):
            bind(wire.a, wire.b)
    # Every additional sheet carrying the same terminal side must have
    # reciprocal, coordinate-exact continuations back to the physical strip.
    terminal_sides = {pin for ends in terminal_edges.values() for pin in ends}
    sources = {
        k
        for k, v in ports.items()
        if devices[v.device].kind in {"supply", "boundary"}
        or (devices[v.device].kind == "dc_supply" and v.role in {"positive", "return"})
    }
    for pin in sorted(pe | terminal_sides | sources):
        kind = "PE" if pin in pe else "TERMINAL" if pin in terminal_sides else "SOURCE"
        points = connections.get(pin, {})
        for n, m in pairwise(sorted(points)):
            for src, dst in ((n, m), (m, n)):
                _check(
                    any(
                        r == "W"
                        and target == dst
                        and any(_near(pt, tip) for tip in points[dst])
                        for r, target, pt in links[src]
                    ),
                    f"{kind}_CONTINUATION {pin} {src} {dst}",
                )
    missing = sorted(pe - _reachable(graph, origins)) if origins else []
    status = "FAIL" if missing else "PASS" if origins and pe - origins else "NOT_RUN"
    return dict(
        verified_sheet_titles=len(sheets),
        status="PASS",
        wires=rows["wires"],
        links=len(observed) - rows["wires"],
        endpoints=len(observed) * 2,
        terminals=len(terminal_edges),
        terminal_round_trips=round_trips,
        tables=rows,
        references=sum(len(r) for r in links.values()),
        protective_bonding=dict(status=status, missing=missing),
    )
