"""Derive terminal destinations and printable schedules from actual connections."""

import re
from collections import defaultdict
from dataclasses import dataclass, replace
from itertools import zip_longest

from .iec import open_pe_paths
from .model import index
from .scene import Label, Page, Stroke
from .typography import TECHNICAL_FONT, drawing_font, text_width


@dataclass(frozen=True)
class SheetRef:
    number: str
    wire_id: str

    def __str__(self):
        return self.number


def natural(value):
    return tuple(
        (0, int(s)) if s.isdecimal() else (1, s.casefold())
        for s in re.split(r"(\d+)", value)
    )


def tags(p):
    strips = index(p, "strips")
    ports = index(p, "ports")
    devices = index(p, "devices")
    terminal_tags = {
        side: f"{strips[t.strip].enclosure}/{strips[t.strip].tag}:{t.position}:{direction}"
        for t in p.terminals
        for side, direction in ((t.inner, "IN"), (t.outer, "OUT"))
    }

    def tag(ref):
        if ref in terminal_tags:
            return terminal_tags[ref]
        port = ports[ref]
        dev = devices[port.device]
        return f"{dev.enclosure}/{dev.tag}:{port.physical_pin or port.label}"

    return tag


def destinations(project, tag):
    """Keep parallel leads separate and retain unconnected terminal sides."""
    cables, cores = index(project, "cables"), index(project, "cores")
    nets, potentials = index(project, "nets"), index(project, "potentials")
    peers = defaultdict(list)
    for wire in sorted(project.wires, key=lambda w: natural(w.id)):
        for pin, other in ((wire.a, wire.b), (wire.b, wire.a)):
            peers[pin].append(
                dict(
                    id=wire.id,
                    target=tag(other),
                    number=wire.number or "",
                    cable=cables[wire.cable].tag if wire.cable else "",
                    core=cores[wire.core].label if wire.core else "",
                    potential=potentials[nets[wire.net].potential].label,
                )
            )
    return peers


def connection_fields(peers, terminal):
    return {
        f"{side}_{field}": " | ".join(r[field] or "-" for r in peers[port])
        for side, port in (("inner", terminal.inner), ("outer", terminal.outer))
        for field in ("target", "number", "cable", "core", "potential", "id")
    }


def _wrap(text, width):
    # Split long engineering identifiers at glyph boundaries, never truncate.
    rest = str(text or "-")
    while rest:
        hi = len(rest)
        if text_width(rest, 2.5) > width:
            lo = 1
            while hi - lo > 1:
                mid = (hi + lo) // 2
                if text_width(rest[:mid], 2.5) <= width:
                    lo = mid
                else:
                    hi = mid
            # Prefer a whole word. Long unbroken identifiers still wrap
            # at the last fitting glyph and retain every character.
            space = rest.rfind(" ", 1, lo + 1)
            hi = space if space > 0 else lo
        yield rest[:hi]
        rest = rest[hi:].lstrip(" ")


def _grid(
    project, pages, title, subtitle, columns, widths, rows, terminal_ids=(), pe_keys=()
):
    """A3 schedule, separate from functional drawings and their page ordinals."""
    strip = bool(terminal_ids)

    def line(a, b, kind="frame"):
        page.strokes.append(Stroke(a, b, kind))

    def text(x, y, value, width, size=2.5):
        page.labels.append(Label(x, y, value, size, width))

    tr = project.profile.language == "tr"
    xs = [12]
    for width in widths:
        xs.append(xs[-1] + width)
    assert xs[-1] == 408
    y = 0
    # Keep short terminal strips together across page breaks. Avoid a final
    # sheet with a single isolated terminal when both halves fit balanced.
    limit = 22
    if strip and len(rows) > limit:
        import math

        limit = math.ceil(len(rows) / math.ceil(len(rows) / limit))
    count = 0
    for irow, row in enumerate(rows):
        parts = [
            list(_wrap(value, width - 4))
            for value, width in zip(row, widths, strict=True)
        ]
        pe_key = pe_keys[irow] if pe_keys else None
        if strip and pe_key:
            parts[4].append("! PE izi belgesiz" if tr else "! PE unverified")
        height = max(10, 4 + 5 * max(map(len, parts)))
        if height > 224:
            raise ValueError("SCHEDULE_ROW_TOO_TALL")
        strip_break = False
        if (
            strip
            and count
            and row[4].rsplit(":", 1)[0] != rows[irow - 1][4].rsplit(":", 1)[0]
        ):
            rest = 0
            for later in rows[irow:]:
                if later[4].rsplit(":", 1)[0] != row[4].rsplit(":", 1)[0]:
                    break
                rest += 1
            strip_break = (
                rest <= 22
                and count + rest > 22
                or count >= limit
                and len(rows) - irow <= 22
            )
        if y - height < 23 or strip_break:
            count = 0
            page = Page(len(pages) + 1, "report", title, 420, 297)
            pages.append(page)
            text(12, 280, title, 218, 4)
            text(232, 280, subtitle, 176, 3)
            text(12, 271, project.title, 280, 3)
            text(298, 271, project.document, 110, 3)
            for ordinate in (266, 255, 20):
                line((12, ordinate), (408, ordinate))
            for x in xs:
                line((x, 255), (x, 266))
            for col, x, width in zip(columns, xs[:-1], widths, strict=True):
                text(x + 2, 259, col, width - 4)
            text(12, 13, "İNCELEME TASLAĞI" if tr else "REVIEW DRAFT", 97)
            text(111, 13, "REV. " + str(project.revision), 54)
            text(176, 13, project.issue_date.isoformat(), 70)
            text(300, 13, ("Liste sayfası" if tr else "Schedule page"), 60)
            y = 255
        for x in xs:
            line((x, y - height), (x, y))
        for i, (lines, x, width) in enumerate(zip(parts, xs[:-1], widths, strict=True)):
            for j, value in enumerate(lines):
                left = x + 2
                if strip and i == 4:
                    left = x + (width - text_width(value, 2.5)) / 2
                text(left, y - 6 - j * 5, value, width - 4)
                if isinstance(row[i], SheetRef):
                    page.labels[-1].wire_id = row[i].wire_id
                if strip and pe_key and i == 4 and j == len(lines) - 1:
                    page.labels[-1].pe_key = pe_key
                    page.labels[-1].terminal_id = terminal_ids[irow]
                elif strip and i in (0, 4, 8) and value != "-":
                    page.labels[-1].terminal_id = terminal_ids[irow]
                elif pe_key and not strip and i == 0 and j == 0:
                    page.labels[-1].pe_key = pe_key
        if strip:
            # Terminal diagram only. No extra physical conductor is created.
            a, b = xs[4], xs[5]
            mid = y - height / 2
            for x, dx in ((a, 1), (b, -1)):
                line((x, mid), (x + dx * 3.25, mid), "symbol")
                page.marks.append((x + dx * 4, mid))
        count += 1
        y -= height
        line((12, y), (408, y))


def project_pages(sheets, reports):
    """Build a separate navigable book without changing original drawing ordinals."""
    plans = reports.get("terminal-plan", [])
    sections = [*sheets, *plans, *reports.get("schedules", [])]
    anchors = {}
    leads = {}
    for page in sheets:
        for edge in page.strokes:
            if edge.kind in {"wire", "link"}:
                middle = ((edge.a[0] + edge.b[0]) / 2, (edge.a[1] + edge.b[1]) / 2)
                leads[edge.identity] = (page.ordinal, middle)
        for shape in page.shapes:
            if shape.role == "terminal":
                anchors[shape.identity] = (page.ordinal, shape.origin)
    rows = {}
    for n, page in enumerate(plans, len(sheets) + 1):
        for label in page.labels:
            if label.terminal_id and not label.pe_key and 185 < label.x < 235:
                rows.setdefault(label.terminal_id, (n, (label.x, label.y)))

    # A status link never replaces the terminal's own round trip.
    issues, origins, terminal_origins = {}, {}, {}
    first_report = len(sheets) + len(plans) + 1
    for n, page in enumerate(sections, 1):
        for t in page.labels:
            if t.pe_key:
                table = issues if n >= first_report else origins
                table.setdefault(t.pe_key, (n, (t.x, t.y)))
                if t.terminal_id in anchors:
                    terminal_origins.setdefault(t.pe_key, anchors[t.terminal_id])
    # Several untraced paths can share one sheet. Return to each actual
    # terminal even when the title block has space for only one warning.
    origins.update(terminal_origins)

    def link(label, n):
        if label.pe_key:
            table = origins if n >= first_report else issues
            if label.pe_key in table:
                target, point = table[label.pe_key]
                return replace(label, target_page=target, target_xy=point)
        technical = n <= len(sheets)
        key = label.terminal_id
        if label.wire_id:
            target, point = leads[label.wire_id]
            if label.text != f"/{target}":
                raise ValueError("SCHEDULE_WIRE_PAGE_MISMATCH")
            if key not in anchors or anchors[key][0] != target:
                return replace(label, target_page=target, target_xy=point)
        if not key:
            return label
        if technical and key not in rows:
            raise ValueError(f"MISSING_TERMINAL_PLAN_ROW {key}")
        # Unused terminals have no circuit. Do not point to a different device.
        if key not in anchors:
            return label
        target, point = rows[key] if technical else anchors[key]
        origin = anchors[key][1] if technical else None
        return replace(label, target_page=target, target_xy=point, reference_xy=origin)

    return [
        replace(page, ordinal=n, labels=[link(t, n) for t in page.labels])
        for n, page in enumerate(sections, 1)
    ]


def cable_schedule(p, page_for):
    """Print conductors, unused positions and whole cables without duplicating wires."""
    tr = p.profile.language == "tr"
    cable_cores = defaultdict(list)
    core_uses = {}
    no_core = defaultdict(list)
    endpoint = tags(p)
    for c in p.cores:
        cable_cores[c.cable].append(c)
    for wire in p.wires:
        if wire.core:
            core_uses[wire.core] = wire
        elif wire.cable:
            no_core[wire.cable].append(wire)

    def line(cable, core=None, wire=None):
        if wire and wire.medium == "cable_link":
            state = "Bağlantı" if tr else "Link"
        elif wire and core:
            state = "Bağlı" if tr else "Assigned"
        elif wire:
            state = "Damar belirsiz" if tr else "Core unspecified"
        elif core and core.spare:
            state = "Yedek" if tr else "Spare"
        else:
            state = "Atanmamış" if tr else "Unassigned"
        fields = (
            [wire.number, endpoint(wire.a), endpoint(wire.b), page_for[wire.id]]
            if wire
            else [""] * 4
        )
        return [cable.tag, core.label if core else "", state, *fields]

    for cable in sorted(p.cables, key=lambda c: natural(c.tag)):
        for core in sorted(cable_cores[cable.id], key=lambda c: natural(c.label)):
            yield line(cable, core, core_uses.get(core.id))
        for wire in sorted(no_core[cable.id], key=lambda w: natural(w.id)):
            yield line(cable, wire=wire)
        if not (cable_cores[cable.id] or no_core[cable.id]):
            yield line(cable)


def schedules(p, sheets, tables):
    tr = p.profile.language == "tr"
    strip_map = index(p, "strips")
    pages = {}
    page_for = {
        s.identity: "/" + str(pg.ordinal)
        for pg in sheets
        for s in pg.strokes
        if s.kind in ("wire", "link")
    }
    wire_refs = {key: SheetRef(page, key) for key, page in page_for.items()}
    peers = destinations(p, tags(p))
    pe_paths = open_pe_paths(p)
    pe_terminals = {
        key: row["ports"][0] for row in pe_paths for key in row["terminals"]
    }

    def target(record):
        if record["id"] in p.proposed_wires:
            return ("ÖNERİ / " if tr else "PROPOSED / ") + record["target"]
        return record["target"]

    def side(record, port, reverse=False, first=True):
        if not record:
            # Padding opposite an extra connection is not an open terminal side.
            empty = ["-"] * 4
            # Original v1 plans repeat an open mark beside each lead. V2
            # counts and labels a physical side exactly once per position.
            if not peers[port] and (first or p.schema_version == "panodraw.project/v1"):
                empty[1] = "AÇIK" if tr else "OPEN"
            return empty[::-1] if reverse else empty
        cable = " / ".join(filter(None, [record["cable"], record["core"]]))
        fields = [wire_refs[record["id"]], target(record), record["number"], cable]
        return fields[::-1] if reverse else fields

    with drawing_font(TECHNICAL_FONT):
        groups = defaultdict(list)
        for t in sorted(
            p.terminals,
            key=lambda t: (natural(strip_map[t.strip].tag), natural(t.position)),
        ):
            groups[strip_map[t.strip].enclosure].append(t)
        for enclosure, terminals in groups.items():
            lines = []
            terminal_ids = []
            for t in terminals:
                strip = strip_map[t.strip]
                sides = zip_longest(peers[t.inner] or [None], peers[t.outer] or [None])
                for i, (a, b) in enumerate(sides):
                    terminal_ids.append(t.id)
                    lines.append(
                        side(a, t.inner, first=i == 0)
                        + [strip.tag + ":" + t.position]
                        + side(b, t.outer, True, first=i == 0)
                    )
            cols = (
                (
                    "Pafta",
                    "İç hedef",
                    "Tel",
                    "Kablo / damar",
                    "Klemens",
                    "Kablo / damar",
                    "Tel",
                    "Dış hedef",
                    "Pafta",
                )
                if tr
                else (
                    "Sheet",
                    "Internal target",
                    "Wire",
                    "Cable / core",
                    "Terminal",
                    "Cable / core",
                    "Wire",
                    "External target",
                    "Sheet",
                )
            )
            _grid(
                p,
                pages.setdefault("terminal-plan", []),
                "KLEMENS PLANI" if tr else "TERMINAL PLAN",
                enclosure,
                cols,
                [20, 78, 24, 51, 50, 51, 24, 78, 20],
                lines,
                terminal_ids,
                [pe_terminals.get(k) for k in terminal_ids],
            )

        def report(title, en, cols, en_cols, widths, rows, pe_keys=()):
            if rows:
                _grid(
                    p,
                    pages.setdefault("schedules", []),
                    title if tr else en,
                    ("Kayıt" if tr else "Records") + "  " + str(len(rows)),
                    cols if tr else en_cols,
                    widths,
                    rows,
                    pe_keys=pe_keys,
                )

        rows = []
        for ch in tables["io"]:
            for r in peers[ch["port"]] or [None]:
                rows.append(
                    [
                        ch["direction"],
                        ch["endpoint"],
                        ch["name"],
                        ch["address"],
                        r["number"] if r else "",
                        target(r) if r else "",
                        wire_refs[r["id"]] if r else "",
                    ]
                )
        report(
            "GİRİŞ VE ÇIKIŞLAR",
            "INPUTS AND OUTPUTS",
            ("Tip", "PLC ucu", "İşlev", "Adres", "Tel", "Bağlantı", "Pafta"),
            ("Type", "PLC port", "Function", "Address", "Wire", "Connection", "Sheet"),
            [22, 68, 116, 44, 26, 98, 22],
            rows,
        )

        def network_sheet(ids):
            keys = ids.split()
            addresses = sorted({page_for[k] for k in keys}, key=natural)
            if len(addresses) == 1:
                return wire_refs[keys[0]]
            return " ".join(addresses)

        report(
            "HABERLEŞME",
            "NETWORK",
            ("Kablo", "Protokol", "Bağlantılar", "Pafta"),
            ("Cable", "Protocol", "Connections", "Sheet"),
            [47, 52, 256, 41],
            [
                [
                    r["cable_tag"],
                    r["protocol"],
                    r["connections"],
                    network_sheet(r["wire_ids"]),
                ]
                for r in tables["network"]
            ],
        )
        report(
            "MALZEME LİSTESİ",
            "MATERIALS",
            ("Konum", "Etiket", "Tür", "Açıklama", "Üretici", "Model", "Adet"),
            ("Location", "Tag", "Kind", "Description", "Maker", "Model", "Qty"),
            [42, 42, 50, 126, 55, 58, 23],
            [
                [
                    r[k]
                    for k in (
                        "enclosure",
                        "tag",
                        "kind",
                        "description",
                        "manufacturer",
                        "model",
                        "quantity",
                    )
                ]
                for r in tables["bom"]
            ],
        )
        cables = index(p, "cables")
        cores = index(p, "cores")
        report(
            "TEL VE BAĞLANTI LİSTESİ",
            "WIRE SCHEDULE",
            ("Tel", "Başlangıç", "Bitiş", "Kablo", "Damar", "Pafta")
            + (("Durum",) if p.proposed_wires else ()),
            ("Wire", "From", "To", "Cable", "Core", "Sheet")
            + (("Status",) if p.proposed_wires else ()),
            [26, 99, 99, 57, 49, 26, 40]
            if p.proposed_wires
            else [26, 119, 119, 57, 49, 26],
            [
                [
                    r["number"],
                    r["from_tag"],
                    r["to_tag"],
                    cables[r["cable"]].tag if r["cable"] else "",
                    cores[r["core"]].label if r["core"] else "",
                    wire_refs[r["id"]],
                    *(
                        [("ÖNERİ" if tr else "PROPOSED") if r["proposed"] else ""]
                        if p.proposed_wires
                        else []
                    ),
                ]
                for r in sorted(
                    tables["wires"], key=lambda r: natural(r["number"] or r["id"])
                )
            ],
        )
        report(
            "KABLO VE DAMAR PLANI",
            "CABLE AND CORE PLAN",
            ("Kablo", "Damar", "Durum", "Tel", "Başlangıç", "Bitiş", "Pafta"),
            ("Cable", "Core", "Status", "Wire", "From", "To", "Sheet"),
            [45, 40, 50, 25, 106, 106, 24],
            list(cable_schedule(p, wire_refs)),
        )
        report(
            "PANO İÇİ MODÜL SIRASI",
            "LOCAL MODULE ORDER",
            ("Konum", "Veri yolu", "Arayüz", "Sıra", "Cihaz", "Kaynak"),
            ("Location", "Bus", "Interface", "Position", "Device", "Source"),
            [54, 70, 80, 30, 82, 80],
            [
                [
                    row[k]
                    for k in (
                        "enclosure",
                        "bus",
                        "interface",
                        "position",
                        "tag",
                        "source",
                    )
                ]
                for row in tables["module_bus"]
            ],
        )
        # Separate untraced PE paths from verified wire continuity. A printed
        # list of missing evidence must never create a jumper in the netlist.
        tag = tags(p)
        wires = index(p, "wires")
        report(
            "KAYNAĞA KADAR İZLENEMEYEN PE UÇLARI",
            "PE ENDPOINTS WITHOUT A TRACED SOURCE",
            ("Durum", "Bağlı uçlar", "Tel", "Pafta", "Eksik bilgi"),
            ("Status", "Connected endpoints", "Wire", "Sheet", "Missing information"),
            [33, 145, 46, 38, 134],
            [
                [
                    row["status"],
                    " / ".join(tag(pin) for pin in row["ports"]),
                    ", ".join(wires[key].number or key for key in row["wires"]),
                    ", ".join(
                        sorted({page_for[key] for key in row["wires"]}, key=natural)
                    ),
                    ("PE kaynağı belirtilmemiş" if tr else "PE origin not declared")
                    if row["status"] == "NOT_RUN"
                    else (
                        "PE kaynağına bağlantı belgelenmeli"
                        if tr
                        else "Path to PE source requires evidence"
                    ),
                ]
                for row in pe_paths
            ],
            pe_keys=[row["ports"][0] for row in pe_paths],
        )
        report(
            "AÇIK GEREKSİNİMLER",
            "OPEN INPUTS",
            ("No", "Kapsam", "Beklenen bilgi"),
            ("ID", "Scope", "Required information"),
            [28, 130, 238],
            [
                [req.id, req.description, req.input_needed]
                for req in p.requirements
                if req.input_needed
            ],
        )
        for seq in pages.values():
            for pg in seq:
                pg.labels.append(
                    Label(376, 13, f"{pg.ordinal:02d}/{len(seq):02d}", 2.5, 30)
                )
    return pages
