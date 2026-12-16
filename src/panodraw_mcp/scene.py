"""Plan electrical paths and resolve references against final paper geometry."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field

from .model import Project, index
from .typography import text_width, wrap


@dataclass
class Stroke:
    a: tuple[float, float]
    b: tuple[float, float]
    kind: str = "symbol"
    identity: str = ""
    start: str = ""
    end: str = ""


@dataclass
class Label:
    x: float
    y: float
    text: str
    size: float = 2.5
    width: float = 100
    target_page: int | None = None
    target_xy: tuple[float, float] | None = None
    reference_xy: tuple[float, float] | None = None


@dataclass
class Page:
    ordinal: int
    family: str
    title: str
    width: float
    height: float
    strokes: list[Stroke] = field(default_factory=list)
    marks: list[tuple[float, float]] = field(default_factory=list)
    labels: list[Label] = field(default_factory=list)
    composed: bool = False


def snapshot(pages):
    return [asdict(page) for page in pages]


def circuit_paths(wires, terminals, device_paths, port_order):
    """Lay out explicit feedthroughs and device functions without merging their nets."""
    by_port = defaultdict(list)
    for w in wires:
        by_port[w.a].append(w)
        by_port[w.b].append(w)
    bridges = {}
    for t in terminals:
        if len(by_port[t.inner]) == len(by_port[t.outer]) == 1:
            a, b = by_port[t.inner][0], by_port[t.outer][0]
            if a.net == b.net and a.id != b.id:
                bridges[t.inner] = (t.outer, b)
                bridges[t.outer] = (t.inner, a)
    for link in device_paths:
        if len(by_port[link.a]) == len(by_port[link.b]) == 1:
            bridges[link.a] = (link.b, by_port[link.b][0])
            bridges[link.b] = (link.a, by_port[link.a][0])
    seen = set()

    def end_order(endpoint):
        return (endpoint in bridges, *port_order(endpoint))

    ordered = sorted(wires, key=lambda w: (min(end_order(w.a), end_order(w.b)), w.id))
    for w in ordered:
        if w.id in seen:
            continue
        begin, end = (w.a, w.b) if end_order(w.a) <= end_order(w.b) else (w.b, w.a)
        path = []
        while w.id not in seen:
            seen.add(w.id)
            path.append((w, begin, end))
            if end not in bridges:
                break
            begin, w = bridges[end]
            end = w.b if w.a == begin else w.a
        yield path


def make_scene(p: Project, view: str) -> list[Page]:
    width, height = (420, 297) if p.profile.paper == "A3" else (297, 210)
    pitch = 32 if view == "TECHNICAL" else 28
    left, right = 50, width - 50
    per_row = max(1, int((right - left) // (106 if view == "TECHNICAL" else 120)))
    per_sheet = int((height - 76) // pitch)
    functions = index(p, "functions")
    ports = index(p, "ports")
    devs = index(p, "devices")
    terminals = index(p, "terminals")
    strips = index(p, "strips")
    nets = index(p, "nets")
    potentials = index(p, "potentials")
    cables = index(p, "cables")
    cores = index(p, "cores")
    channels = {c.port: c for c in p.channels}
    by_port = {v: t.id for t in p.terminals for v in (t.inner, t.outer)}
    device_links = {frozenset((link.a, link.b)): link for link in p.device_paths}
    occurrences = defaultdict(list)
    pages = []
    drawn_bridges = set()
    relations = []
    reference_tags = {}
    used = set()
    if p.diagrams:
        from .diagrams import Composition

        composer = Composition(p, (width, height), occurrences)
        for diagram in sorted(p.diagrams, key=lambda d: d.id):
            page, bridges, functional_refs = composer.draw(diagram, len(pages) + 1)
            pages.append(page)
            drawn_bridges.update(bridges)
            relations.extend(
                ((page.ordinal, *a), (page.ordinal, *b), role)
                for a, b, role in functional_refs
            )
        used = composer.used
        reference_tags = composer.reference_tags
    if p.profile.require_functional_controls:
        control_coverage(p, composer if p.diagrams else None, drawn_bridges)
    groups = defaultdict(list)
    for w in p.wires:
        if w.id not in used:
            groups[functions[w.function].family].append(w)

    def port_order(port):
        connector = ports[port]
        owner = devs[connector.device]
        priority = {"supply": 0, "sensor": 1, "switch": 1, "plc": 2}.get(owner.kind, 3)
        return (connector.role == "pe", priority, owner.tag, connector.label, port)

    for family, wires in sorted(groups.items()):
        by_function = defaultdict(list)
        for wire in wires:
            by_function[wire.function].append(wire)
        rows = []
        for func, members in sorted(by_function.items()):
            for path in circuit_paths(members, p.terminals, p.device_paths, port_order):
                rows.extend(
                    (func, path[k : k + per_row]) for k in range(0, len(path), per_row)
                )
        for start in range(0, len(rows), per_sheet):
            page = Page(
                len(pages) + 1, family, family.replace("_", " ").upper(), width, height
            )
            pages.append(page)
            for k, (func, steps) in enumerate(rows[start : start + per_sheet]):
                y = height - 57 - k * pitch
                span = (right - left) / len(steps)
                if k == 0 or rows[start + k - 1][0] != func:
                    page.labels.append(
                        Label(left, y + 11, functions[func].title, 2.5, right - left)
                    )
                for i, (wire, a, b) in enumerate(steps):
                    x1 = left + i * span + (5 if i else 0)
                    x2 = left + (i + 1) * span - (5 if i + 1 < len(steps) else 0)
                    if i:
                        previous = steps[i - 1][2]
                        if (
                            link := device_links.get(frozenset((previous, a)))
                        ) is not None:
                            draw_device_path(page, link.kind, x1 - 10, x1, y)
                            d = devs[ports[a].device]
                            page.labels.append(
                                Label(x1 - 13, y - 5, d.tag, 3, span - 12)
                            )
                            drawn_bridges.add(link.id)
                        else:
                            t = terminals[by_port[a]]
                            page.strokes.append(
                                Stroke(
                                    (x1 - 10, y), (x1, y), "terminal", t.id, previous, a
                                )
                            )
                            page.marks.append((x1 - 5, y))
                            s = strips[t.strip]
                            page.labels.append(
                                Label(
                                    x1 - 12,
                                    y - 5,
                                    f"{s.tag}:{t.position}",
                                    2.5,
                                    span - 12,
                                )
                            )
                            drawn_bridges.add(t.id)
                    kind = "link" if wire.medium == "cable_link" else "wire"
                    page.strokes.append(Stroke((x1, y), (x2, y), kind, wire.id, a, b))
                    potential = potentials[nets[wire.net].potential]
                    fields = [wire.number, nets[wire.net].label, potential.label]
                    if wire.cable:
                        fields.append(
                            cables[wire.cable].tag
                            + (" / " + cores[wire.core].label if wire.core else " / ?")
                        )
                    signal = "  |  ".join(str(v) for v in fields if v)
                    page.labels.append(Label(x1 + 12, y + 2, signal, 2.5, x2 - x1 - 14))
                    if not i:
                        add_endpoint(
                            page,
                            a,
                            x1,
                            y,
                            True,
                            view,
                            ports,
                            devs,
                            by_port,
                            terminals,
                            strips,
                            channels,
                            occurrences,
                        )
                    else:
                        occurrences[a].append((page.ordinal, x1, y))
                    if i + 1 == len(steps):
                        add_endpoint(
                            page,
                            b,
                            x2,
                            y,
                            False,
                            view,
                            ports,
                            devs,
                            by_port,
                            terminals,
                            strips,
                            channels,
                            occurrences,
                        )
                    else:
                        occurrences[b].append((page.ordinal, x2, y))
                        # The next conductor places the intervening symbol.

    refs = defaultdict(set)

    def pair(a, b, prefix):
        if a == b:
            return
        refs[a].add((prefix, b))
        refs[b].add((prefix, a))

    for a, b, role in relations:
        pair(a, b, role)
    for locations in occurrences.values():
        ordered = sorted(set(locations))
        for a, b in zip(ordered, ordered[1:], strict=False):
            pair(a, b, "W")
    for t in p.terminals:
        if t.id not in drawn_bridges and occurrences[t.inner] and occurrences[t.outer]:
            pair(sorted(occurrences[t.inner])[0], sorted(occurrences[t.outer])[0], "T")

    for link in p.device_paths:
        if link.id not in drawn_bridges and occurrences[link.a] and occurrences[link.b]:
            kind = {
                "normally_open": "NO",
                "normally_closed": "NC",
                "breaker": "CB",
                "coil": "COIL",
            }[link.kind]
            pair(
                sorted(occurrences[link.a])[0],
                sorted(occurrences[link.b])[0],
                f"F-{kind}",
            )

    for (page_no, x, y), destinations in sorted(refs.items()):
        for i, (prefix, target) in enumerate(sorted(destinations)):
            target_no, target_x, target_y = target
            col = min(
                p.profile.columns - 1,
                max(0, int((target_x - 9) / (width - 18) * p.profile.columns)),
            )
            row = min(4, max(0, int((height - 21 - target_y) / (height - 45) * 5)))
            page = pages[page_no - 1]
            # Reference lanes sit under the connection and are independent of the endpoint caption.
            offset = -55 if x >= width / 2 else 3
            text = (
                f"{prefix} /{target_no}.{chr(65 + row)}{col + p.profile.column_origin}"
            )
            alias = reference_tags.get((page_no, x, y)) or reference_tags.get(target)
            if alias:
                text = f"{text} {alias}"
            anchor = (x + offset, y - 8 - i * 3.5)
            if page.composed:
                anchor = place_reference(page, x, y, text)
            page.labels.append(
                Label(*anchor, text, 2.5, 52, target_no, (target_x, target_y), (x, y))
            )
    for page in pages:
        decorate(p, page, len(pages), view)
    return pages


def control_coverage(project, composer, drawn):
    wired = {port for wire in project.wires for port in (wire.a, wire.b)}
    devices = index(project, "devices")
    ports = index(project, "ports")
    expected_paths = {
        path.id
        for path in project.device_paths
        if devices[ports[path.a].device].kind in {"relay", "contactor"}
        and (path.a in wired or path.b in wired)
    }
    expected_symbols = {
        port.device
        for port in project.ports
        if port.id in wired and devices[port.device].kind in {"sensor", "load"}
    }
    expected_channels = {channel.id for channel in project.channels}
    missing = expected_paths - drawn
    missing |= expected_symbols - (composer.control_symbols if composer else set())
    missing |= expected_channels - (composer.control_channels if composer else set())
    if missing:
        raise ValueError(
            f"FUNCTIONAL_CONTROL_COVERAGE_MISSING {', '.join(sorted(missing))}"
        )


def stroke_hits_box(stroke, box):
    start, finish = 0.0, 1.0
    for axis in (0, 1):
        coordinate = stroke.a[axis]
        delta = stroke.b[axis] - coordinate
        low, high = box[axis], box[axis + 2]
        if delta == 0:
            if not low <= coordinate <= high:
                return False
            continue
        a, b = sorted(((low - coordinate) / delta, (high - coordinate) / delta))
        start, finish = max(start, a), min(finish, b)
        if start > finish:
            return False
    return True


def place_reference(page, x, y, text):
    width = text_width(text, 2.5)
    offsets = (4, -width - 4, 13, -width - 13)
    occupied = [
        (
            label.x,
            label.y - 0.85,
            label.x + text_width(label.text, label.size),
            label.y + label.size,
        )
        for label in page.labels
    ]
    vertical = (
        (12, 17, -8, 5, -13, -18)
        if y > page.height * 0.78
        else (-8, 5, -13, 10, -18, 15, -23, 20)
    )
    for dy in vertical:
        for dx in offsets:
            left, bottom = x + dx, y + dy
            box = (left, bottom - 0.85, left + width, bottom + 2.5)
            if not (
                17 < box[0]
                and box[2] < page.width - 10
                and 25 < box[1]
                and box[3] < page.height - 40
            ):
                continue
            if not any(
                box[0] < right + 0.4
                and other_left - 0.4 < box[2]
                and box[1] < top + 0.4
                and other_bottom - 0.4 < box[3]
                for other_left, other_bottom, right, top in occupied
            ):
                ink_box = (box[0] - 0.45, box[1] - 0.45, box[2] + 0.45, box[3] + 0.45)
                if not any(stroke_hits_box(stroke, ink_box) for stroke in page.strokes):
                    return left, bottom
    raise ValueError(f"NO_REFERENCE_LABEL_SPACE {page.family} {text}")


def draw_device_path(page: Page, kind: str, left: float, right: float, y: float):
    page.marks.extend(((left, y), (right, y)))
    if kind == "coil":
        points = [
            (left, y),
            (left + 2, y),
            (left + 2, y + 2),
            (right - 2, y + 2),
            (right - 2, y - 2),
            (left + 2, y - 2),
            (left + 2, y),
        ]
        page.strokes.extend(
            Stroke(a, b) for a, b in zip(points, points[1:], strict=False)
        )
        page.strokes.append(Stroke((right - 2, y), (right, y)))
        return
    page.strokes.append(
        Stroke((left, y), (right - 2, y if kind == "normally_closed" else y + 4))
    )
    page.strokes.append(Stroke((right - 2, y), (right, y)))
    if kind == "breaker":
        page.strokes.append(Stroke((left + 2, y + 3), (left + 4, y + 1)))


def add_endpoint(
    page,
    port_id,
    x,
    y,
    begin,
    view,
    ports,
    devices,
    by_port,
    terminals,
    strips,
    channels,
    occurrences,
):
    port = ports[port_id]
    device = devices[port.device]
    occurrences[port_id].append((page.ordinal, x, y))
    page.marks.append((x, y))
    channel = channels.get(port_id)
    tag = f"{device.enclosure}/{device.tag}"
    alias = port.physical_pin or port.label
    if port_id in by_port:
        t = terminals[by_port[port_id]]
        tag = f"{strips[t.strip].tag}:{t.position}"
        alias = "IN" if port_id == t.inner else "OUT"
    elif channel:
        alias = channel.address or port.label
    suffix = (
        f" {alias}"
        if (
            view == "TECHNICAL"
            or channel
            or port_id in by_port
            or port.interface
            or device.kind == "drive"
            or port.role == "pe"
        )
        else ""
    )
    at = x - 39 if begin else x + 3
    endpoint_lines = wrap(tag + suffix, 3, 39)
    if len(endpoint_lines) > 2:
        raise ValueError(f"ENDPOINT_TAG_REQUIRES_SHORTER_NAME {port_id}")
    for i, line in enumerate(reversed(endpoint_lines)):
        page.labels.append(Label(at, y + 3 + i * 4.5, line, 3, 39))
    if view == "SIMPLE" and (channel or device.description):
        label = channel.name if channel else device.description
        lines = wrap(label, 2.5, 39)
        if len(lines) > 2:
            raise ValueError(f"ENDPOINT_LABEL_REQUIRES_SHORTER_DESCRIPTION {port_id}")
        for i, line in enumerate(lines):
            page.labels.append(Label(at, y - 5 - i * 4, line, 2.5, 39))
    sign = -1 if begin else 1
    if device.kind == "terminal":
        return
    tip = (x + sign * 5, y)
    page.strokes.append(Stroke((x, y), tip))
    if device.kind == "motor":
        center = x + sign * 8
        for a, b in (
            ((center - 2, y - 1.8), (center - 2, y + 1.8)),
            ((center - 2, y + 1.8), (center, y)),
            ((center, y), (center + 2, y + 1.8)),
            ((center + 2, y + 1.8), (center + 2, y - 1.8)),
        ):
            page.strokes.append(Stroke(a, b))
    elif device.kind in {"switch", "contactor", "protection", "relay"}:
        page.strokes.append(Stroke(tip, (x + sign * 10, y + 2)))
    else:
        xa, xb = sorted((tip[0], tip[0] + sign * 4))
        polygon = [(xa, y - 2), (xa, y + 2), (xb, y + 2), (xb, y - 2), (xa, y - 2)]
        for a, b in zip(polygon, polygon[1:], strict=False):
            page.strokes.append(Stroke(a, b))


def decorate(p: Project, page: Page, total: int, view: str):
    w, h = page.width, page.height
    for y in (9, 24, h - 21, h - 9):
        page.strokes.append(Stroke((9, y), (w - 9, y)))
    for x in (9, w - 9):
        page.strokes.append(Stroke((x, 9), (x, h - 9)))
    for c in range(p.profile.columns):
        x = 9 + c * (w - 18) / p.profile.columns
        page.labels.append(
            Label(x + 4, h - 17, str(c + p.profile.column_origin), width=15)
        )
    for r in range(5):
        page.labels.append(Label(11, h - 26 - r * (h - 45) / 5, chr(65 + r), width=10))
    notice = (
        "TASLAK / İMALAT İÇİN DEĞİLDİR"
        if p.profile.language == "tr"
        else "REVIEW DRAFT / NOT FOR CONSTRUCTION"
    )
    page.labels.extend(
        (
            Label(21, h - 31, page.title, 4, w - 46),
            Label(12, 17, p.title, 3, w * 0.43),
            Label(
                w * 0.50,
                17,
                f"{p.document}  |  {p.revision}  |  {p.issue_date}",
                width=w * 0.45,
            ),
            Label(12, 11, notice, width=w * 0.49),
            Label(w * 0.63, 11, f"{view}  {page.ordinal}/{total}", width=w * 0.32),
        )
    )
