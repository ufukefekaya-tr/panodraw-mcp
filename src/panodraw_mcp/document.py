"""Sheet frame, navigation grid and title-block fields."""

from collections import Counter

from .captions import SEPARATOR, format_caption
from .scene import Label, Stroke
from .typography import drawing_font, fit, text_width

_TR_FUNCTIONS = {
    "incoming": "ANA GİRİŞ",
    "distribution": "GÜÇ DAĞITIMI",
    "motor_power": "MOTOR GÜÇ DEVRESİ",
    "motor_control": "MOTOR KUMANDASI",
    "drive_power": "SÜRÜCÜ GÜÇ DEVRESİ",
    "servo_power": "SERVO GÜÇ DEVRESİ",
    "heater_power": "ISITICI GÜÇ DEVRESİ",
    "dc_supply": "DC BESLEME",
    "dc_consumers": "DC DAĞITIMI",
    "controls": "KUMANDA VE SİNYAL",
    "valve_control": "VALF KUMANDASI",
    "field_input": "SAHA GİRİŞİ",
    "field_inputs": "SAHA GİRİŞLERİ",
    "field_output": "SAHA ÇIKIŞI",
    "field_outputs": "SAHA ÇIKIŞLARI",
    "analog_input": "ANALOG GİRİŞ",
    "analog_output": "ANALOG ÇIKIŞ",
    "network": "HABERLEŞME",
    "plc_io": "PLC GİRİŞ / ÇIKIŞ",
    "pump_control": "POMPA KUMANDASI",
    "motor_feedback": "MOTOR GERİ BESLEMESİ",
    "fan_control": "FAN KUMANDASI",
    "heater_control": "ISITICI KUMANDASI",
    "belt_control": "BANT KUMANDASI",
    "external_state": "HARİCİ DURUM",
    "ethernet": "Ethernet",
    "ethercat": "EtherCAT",
    "rs485": "RS-485",
}


def printed_family(project, page):
    if getattr(project, "coupling", None) is None:
        return page.family.upper()
    name = {"plc_io": "PLC I/O", "ethercat": "EtherCAT", "rs485": "RS-485"}.get(
        page.family, page.family.upper().replace("_", " ")
    )
    return (
        _TR_FUNCTIONS.get(page.family, name)
        if project.profile.language == "tr"
        else name
    )


def name_sheets(pages, groups):
    """Name the packed sheets in printed order, including shared-family lanes."""
    grouped = [tuple(dict.fromkeys(names)) for names in groups]
    titles = [SEPARATOR.join(parts) for parts in grouped]
    totals = Counter(titles)
    occurrences = Counter()
    for page, parts, title in zip(pages, grouped, titles, strict=True):
        occurrences[title] += 1
        page.title_parts = parts
        page.title_suffix = (
            f" ({occurrences[title]}/{totals[title]})" if totals[title] > 1 else ""
        )
        page.title = title + page.title_suffix


def sheet_title_lines(title):
    return format_caption(title.split(SEPARATOR)).lines


def _caption(page):
    with drawing_font(page.font):
        return format_caption(page.title_parts or (page.title,), page.title_suffix)


def sheet_info(project, page):
    info = dict(
        ordinal=page.ordinal,
        family=page.family,
        title=page.title,
        representation="functional" if page.composed else "wiring",
    )
    if getattr(project, "coupling", None) is not None:
        caption = _caption(page)
        info.update(
            function_ids=list(page.function_ids),
            printed_family=printed_family(project, page),
            title_lines=caption.lines,
            title_overflow=caption.overflow,
        )
    return info


def has_sheet_caption(page):
    """The checked text must be in the title cell, not only above a circuit."""
    x, _, _ = title_area(page.width)
    if (
        page.title_parts
        and page.title != SEPARATOR.join(page.title_parts) + page.title_suffix
    ):
        return False
    lines = _caption(page).lines
    expected = (
        [(43.5, lines[0])] if len(lines) == 1 else [(45.8, lines[0]), (41.25, lines[1])]
    )
    actual = [(t.y, t.text) for t in page.labels if t.x == x + 34 and 41 < t.y < 49]
    return sorted(actual) == sorted(expected)


def title_area(width):
    """Left edge, right edge and clearance including the sheet legend."""
    right = width - 16
    return right - 162, right, 61


def flow_frame(project, page, total, *, notice=None, proposal=None):
    """Compact landscape review frame with two matching navigation scales."""
    w, h = page.width, page.height
    profile = project.profile
    tr = profile.language == "tr"
    info = profile.drawing_info

    def rule(a, b):
        page.strokes.append(Stroke(a, b, "frame"))

    def text(x, y, value, width, size=2.5):
        if text_width(value, size) > width:
            raise ValueError(f"DOCUMENT_FIELD_TOO_LONG {value}")
        page.labels.append(Label(x, y, value, size, width))

    r = w - 9
    for y in [9, 18, h - 18, h - 9]:
        rule((9, y), (r, y))
    for x in [9, r]:
        rule((x, 9), (x, h - 9))
    pitch = (r - 9) / profile.columns
    for i in range(profile.columns):
        x = 9 + i * pitch
        if i:
            rule((x, 9), (x, 18))
            rule((x, h - 18), (x, h - 9))
        value = str(i + profile.column_origin)
        for y in [12.3, h - 14.7]:
            text(x + (pitch - text_width(value, 2.5)) / 2, y, value, pitch)
    for i in range(5):
        top = h - 21 - i * (h - 60) / 5
        for edge, dx in [(9, 3), (r, -5)]:
            if i:
                rule((edge, top), (edge + dx, top))
            text(edge + dx, top - (h - 60) / 10 - 1, chr(65 + i), 4)
    x, r, _ = title_area(w)
    caption = _caption(page).lines
    double = len(caption) == 2
    # Reserve one 9.5 mm caption cell inside the existing 61 mm clearance.
    for y in (23.5, 29, 34.5, 40, 49.5, 55):
        rule((x, y), (r, y))
    for u in [x, x + 32, r]:
        rule((u, 18), (u, 55))
    for u in [x + 94, x + 118]:
        rule((u, 18), (u, 34.5))
    rows = [
        ("PROJE" if tr else "PROJECT", project.title),
        ("PAFTA ADI" if tr else "SHEET TITLE", caption[0]),
        (
            "DURUM" if tr else "STATUS",
            notice
            or (
                "TASLAK / İMALAT İÇİN DEĞİLDİR"
                if tr
                else "REVIEW DRAFT / NOT FOR CONSTRUCTION"
            ),
        ),
        (
            "BELGE" if tr else "DOCUMENT",
            project.document,
            "PAFTA" if tr else "SHEET",
            f"{page.ordinal:02d}/{total:02d}",
        ),
        (
            "İŞLEV" if tr else "FUNCTION",
            printed_family(project, page),
            "TARİH" if tr else "DATE",
            project.issue_date.isoformat(),
        ),
        (
            "HAZIRLAYAN" if tr else "DRAWN BY",
            info.drawn_by or "Panodraw MCP",
            "REV.",
            str(project.revision),
        ),
    ]
    for i, row in enumerate(rows):
        for j, value in enumerate(row):
            y = (51.2, 43.5, 36.2, 30.7, 25.2, 19.7)[i]
            if double and i == 1 and j == 1:
                y = 45.8
            text(
                x + [2, 34, 96, 120][j],
                y,
                value,
                [28, 125 if i < 3 else 58, 20, 39][j],
                3.2
                if (i, j) == (1, 1) and not double and text_width(value, 3.2) <= 125
                else 2.5,
            )
        if double and i == 1:
            text(x + 34, 41.25, caption[1], 125)
    details = [profile.paper, "ÖLÇEKSİZ" if tr else "NTS", "TECHNICAL"]
    if info.installation:
        details.insert(0, info.installation)
    if proposal:
        details.insert(0, proposal)
    line = "   /   ".join(details)
    text(r - text_width(line, 2.5) - 1, 57, line, 160)


def flag_untraced_pe(project, page, pending):
    """One status-field link to the first affected group on this sheet."""
    groups = {
        pending[s.identity]
        for s in page.strokes
        if s.kind == "wire" and s.identity in pending
    }
    if groups:
        x, right, _ = title_area(page.width)
        value = (
            "! PE kaynağı doğrulanmadı"
            if project.profile.language == "tr"
            else "! PE source unverified"
        )
        page.labels.append(
            Label(x + 110, 36.2, value, 2.5, right - x - 112, pe_key=min(groups))
        )


def decorate(project, page, total):
    tr = project.profile.language == "tr"
    notice = (
        "TASLAK / İMALAT İÇİN DEĞİLDİR" if tr else "REVIEW DRAFT / NOT FOR CONSTRUCTION"
    )
    proposal = None
    if page.composed and project.proposed_wires:
        ids = {
            s.identity for s in page.strokes if s.kind == "wire"
        } & project.proposed_wires
        if ids:
            labels = {w.id: w.number or w.id for w in project.wires if w.id in ids}
            prefix = "ÖNERİ" if project.profile.language == "tr" else "PROPOSED"
            title = (
                page.title + " / " + prefix + " " + ", ".join(sorted(labels.values()))
            )
            if getattr(project, "coupling", None) is not None:
                proposal = prefix + " / " + ("TEL LİSTESİ" if tr else "WIRE LIST")
            elif text_width(title, 2.75) <= min(125, (page.width - 18) * 0.32 - 5):
                page.title = title
            else:
                notice += (
                    " / " + prefix + " / " + ("TEL LİSTESİ" if tr else "WIRE LIST")
                )
    if getattr(project, "coupling", None) is not None:
        return flow_frame(project, page, total, notice=notice, proposal=proposal)
    width, height = page.width, page.height
    left, right = 9, width - 9
    profile = project.profile
    info = profile.drawing_info

    def rule(a, b):
        page.strokes.append(Stroke(a, b, "frame"))

    def cell(label, value, a, b, y, size=2.75):
        available = b - a - 5
        page.labels.extend(
            (
                Label(a + 2, y + 6.4, label, 2.5, available),
                Label(a + 2, y + 1.9, fit(value, size, available), size, available),
            )
        )

    a, b, c, d, e = [left + f * (right - left) for f in (0, 0.38, 0.70, 0.83, 1)]
    for x in (left, right):
        rule((x, 9), (x, height - 9))
    for y in (9, height - 21, height - 9):
        rule((left, y), (right, y))
    for col in range(profile.columns):
        x = left + col * (right - left) / profile.columns
        if col:
            rule((x, height - 21), (x, height - 9))
        value = str(col + profile.column_origin)
        center = x + (right - left) / (2 * profile.columns)
        page.labels.append(
            Label(center - text_width(value, 3) / 2, height - 16.5, value, 3, 15)
        )
    for row in range(5):
        top = height - 21 - row * (height - 60) / 5
        if row:
            rule((left, top), (left + 6, top))
            rule((right - 4, top), (right, top))
        page.labels.append(
            Label(11, top - (height - 60) / 10 - 1, chr(65 + row), width=5)
        )

    page.labels.append(Label(21, height - 31, page.title, 4, width - 46))
    # Explain the continuation categories actually present on this page.
    roles = {label.text.split()[0] for label in page.labels if label.target_page}
    legend = "     ".join(
        value
        for k, value in (
            ("W", "W   Uç devamı" if tr else "W   Port continuation"),
            ("R", "R   Bobin / kontak" if tr else "R   Coil / contact"),
            ("T", "T   Klemens" if tr else "T   Terminal"),
        )
        if k in roles
    )
    room = width - 45 - text_width(page.title, 4)
    if legend and text_width(legend, 2.5) <= room:
        page.labels.append(
            Label(right - 6 - text_width(legend, 2.5), height - 30, legend, 2.5, room)
        )
    for x in (b, c, d):
        rule((x, 9), (x, 39))
    for y in (19, 29, 39):
        rule((left, y), (right, y))

    cell("PROJE" if tr else "PROJECT", project.title, a, b, 29)
    cell("PAFTA ADI" if tr else "SHEET TITLE", page.title, b, c, 29)
    cell("PAFTA" if tr else "SHEET", f"{page.ordinal:02d}/{total:02d}", c, d, 29)
    cell("GÖRÜNÜŞ" if tr else "VIEW", "TECHNICAL", d, e, 29)
    cell("BELGE NO" if tr else "DOCUMENT NO.", project.document, a, b, 19)
    cell("PAFTA KODU" if tr else "SHEET ID", page.family.upper(), b, c, 19)
    cell("REVİZYON" if tr else "REVISION", str(project.revision), c, d, 19)
    cell("TARİH" if tr else "DATE", project.issue_date.isoformat(), d, e, 19)
    cell("DURUM" if tr else "STATUS", notice, a, b, 9)
    mid = (b + c) / 2 if info.installation else b
    if info.installation:
        rule((mid, 9), (mid, 19))
        cell("TESİS / PANO" if tr else "INSTALLATION", info.installation, b, mid, 9)
    cell(
        "OLUŞTURAN" if tr else "GENERATED BY",
        info.drawn_by or "Panodraw MCP",
        mid,
        c,
        9,
    )
    cell("FORMAT", profile.paper, c, d, 9)
    cell("ÖLÇEK" if tr else "SCALE", "ÖLÇEKSİZ" if tr else "NTS", d, e, 9)
