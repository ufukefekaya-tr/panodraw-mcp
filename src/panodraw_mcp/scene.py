"""Plan electrical paths and resolve references against final paper geometry."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict, dataclass, field

from .model import Project, index
from .symbols import Shape, Symbols, across, builtin_symbols
from .typography import TECHNICAL_FONT, drawing_font, text_width, wrap


@dataclass
class Stroke:
    a: tuple[float, float]
    b: tuple[float, float]
    kind: str = "symbol"
    identity: str = ""
    start: str = ""
    end: str = ""
    cabled: bool = False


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
    rotation: int = 0
    terminal_id: str | None = None
    pe_key: str | None = None
    wire_id: str | None = None

    def bounds(self, width):
        if self.rotation == 90:
            return (
                self.x - self.size,
                self.y,
                self.x + 0.32 * self.size,
                self.y + width,
            )
        if self.rotation != 0:
            raise ValueError("LABEL_ROTATION_UNSUPPORTED")
        return (self.x, self.y - 0.32 * self.size, self.x + width, self.y + self.size)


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
    font: str = TECHNICAL_FONT
    view: str = "TECHNICAL"
    shapes: list[Shape] = field(default_factory=list)
    junctions: list[tuple[float, float]] = field(default_factory=list)
    function_ids: tuple[str, ...] = ()
    title_parts: tuple[str, ...] = ()
    title_suffix: str = ""


def snapshot(pages):
    return [
        {
            **asdict(page),
            "shapes": [shape_payload(shape) for shape in page.shapes],
        }
        for page in pages
    ]


def shape_payload(shape):
    return {**vars(shape), "parts": [p.model_dump(mode="json") for p in shape.parts]}


def layout_strokes(page):
    yield from page.strokes
    for shape in page.shapes:
        yield from (Stroke(a, b) for a, b in shape.bounds_for_layout())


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


def make_scene(p: Project, view: str = "TECHNICAL") -> list[Page]:
    if view != "TECHNICAL":
        raise ValueError("TECHNICAL_PROFILE_REQUIRED")
    with drawing_font(TECHNICAL_FONT):
        return _make_scene(p)


def _make_scene(p: Project) -> list[Page]:
    from .document import decorate

    if getattr(p, "coupling", None) is not None:
        from .flow import Flow

        return Flow(p).compile()
    symbols = Symbols(p)
    width, height = p.profile.paper_mm
    pitch = 32
    left, right = 50, width - 50
    per_row = max(1, int((right - left) // 106))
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
    reference_slots = {}
    used = set()
    if p.diagrams:
        from .diagrams import Composition

        composer = Composition(p, (width, height), occurrences)
        for diagram in composer.sheet_groups():
            page, bridges, functional_refs = composer.draw(diagram, len(pages) + 1)
            pages.append(page)
            drawn_bridges.update(bridges)
            relations.extend(
                ((page.ordinal, *a), (page.ordinal, *b), role)
                for a, b, role in functional_refs
            )
        used = composer.used
        reference_tags = composer.reference_tags
        reference_slots = composer.reference_slots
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
                            first, second = (x1 - 10, y), (x1, y)
                            if previous != link.a:
                                first, second = second, first
                            draw_device_path(
                                page,
                                symbols.path(link),
                                first,
                                second,
                                link.id,
                                link.kind,
                            )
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
                            page.shapes.append(
                                builtin_symbols()["terminal"].placed(
                                    x1 - 5, y, identity=t.id, role="feedthrough"
                                )
                            )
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
                    if wire.id in p.proposed_wires:
                        fields.append(
                            "ÖNERİ" if p.profile.language == "tr" else "PROPOSED"
                        )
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
                            ports,
                            devs,
                            by_port,
                            terminals,
                            strips,
                            channels,
                            occurrences,
                            symbols,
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
                            ports,
                            devs,
                            by_port,
                            terminals,
                            strips,
                            channels,
                            occurrences,
                            symbols,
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
    local_tags = {}
    terminal_tags = {}
    # Resolve continuations to individual terminals even when two targets
    # occupy the same grid cell. The zone on its own is ambiguous in a PLC bank.
    for port_id, locations in occurrences.items():
        if len(locations) > 1 and port_id in by_port:
            terminal = terminals[by_port[port_id]]
            for location in locations:
                if pages[location[0] - 1].composed:
                    local_tags[location] = f":{terminal.position}"
                    side = "IN" if port_id == terminal.inner else "OUT"
                    terminal_tags[location] = f":{terminal.position} {side}"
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
            row = min(4, max(0, int((height - 21 - target_y) / (height - 60) * 5)))
            page = pages[page_no - 1]
            # Reference lanes sit under the connection and are independent of the endpoint caption.
            offset = -55 if x >= width / 2 else 3
            text = (
                f"{prefix} /{target_no}.{chr(65 + row)}{col + p.profile.column_origin}"
            )
            alias = reference_tags.get((page_no, x, y)) or reference_tags.get(target)
            origin = page_no, x, y
            if prefix == "W":
                if origin in reference_slots or target in reference_slots:
                    alias = terminal_tags.get(origin, alias)
                else:
                    alias = local_tags.get(origin, alias)
            if alias:
                text = f"{text} {alias}"
            anchor = (x + offset, y - 8 - i * 3.5)
            if origin in reference_slots:
                slots = reference_slots[origin]
                if i >= len(slots):
                    raise ValueError(f"NO_REFERENCE_SLOT {page.family} {text}")
                anchor = slots[i]
            elif page.composed:
                anchor = place_reference(page, x, y, text)
            page.labels.append(
                Label(*anchor, text, 2.5, 52, target_no, (target_x, target_y), (x, y))
            )
    for page in pages:
        decorate(p, page, len(pages))
    placed_symbols = {
        (shape.identity, shape.symbol) for page in pages for shape in page.shapes
    }
    connected_ports = {port for wire in p.wires for port in (wire.a, wire.b)}
    for (target, key), binding in symbols.bindings.items():
        attached = bool(connected_ports.intersection(binding.ports.values()))
        if target == "device" and not binding.ports:
            attached = any(
                port in connected_ports and ports[port].device == key for port in ports
            )
        if attached and (key, binding.symbol) not in placed_symbols:
            raise ValueError(f"SYMBOL_BINDING_NOT_DRAWN {key} {binding.symbol}")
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
    # Some compact multi-pole banks have less room between phases than
    # a printed reference needs. Search the adjacent gutters as a fallback.
    wire = text.startswith("W ")
    if wire:
        offsets = tuple(
            dx for gap in (1.35, 4, 8, 13, 22, 31, 40) for dx in (gap, -width - gap)
        )
    occupied = [
        label.bounds(text_width(label.text, label.size)) for label in page.labels
    ]
    vertical = (
        (12, 17, -8, 5, -13, -18)
        if y > page.height * 0.78
        else (-8, 5, -13, 10, -18, 15, -23, 20)
    )
    strokes = list(layout_strokes(page))
    margin = 1.5 if text.startswith("R ") else 0.45
    if wire:
        vertical += tuple(d for n in range(23, 54, 5) for d in (-n, n))
    candidates = [(dx, dy) for dy in vertical for dx in offsets]
    if wire:
        # Stack continuations on the outgoing side of the pin, beside their
        # actual lead. Empty space *inside* a port bank is not a wire label slot.
        leads = [
            (s.b if s.a == (x, y) else s.a)[1] - y
            for s in page.strokes
            if s.kind in {"wire", "link"}
            and s.a[0] == s.b[0] == x
            and (x, y) in (s.a, s.b)
        ]
        candidates.sort(
            key=lambda pair: (
                bool(leads)
                and not any(0 < pair[1] / length < 1 for length in leads if length),
                not (0 < pair[0] < 2 and abs(pair[1]) <= 18) if leads else False,
                abs(pair[1]) + 2 * min(abs(pair[0]), abs(pair[0] + width)),
            )
        )
    for dx, dy in candidates:
        left, bottom = x + dx, y + dy
        box = (left, bottom - 0.85, left + width, bottom + 2.5)
        if not (
            17 < box[0]
            and box[2] < page.width - 10
            and 40 < box[1]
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
            ink_box = (
                box[0] - margin,
                box[1] - margin,
                box[2] + margin,
                box[3] + margin,
            )
            if not any(stroke_hits_box(stroke, ink_box) for stroke in strokes):
                return left, bottom
    raise ValueError(f"NO_REFERENCE_LABEL_SPACE {page.family} {text}")


def draw_device_path(
    page: Page, symbol, a, b, identity, role, *, include_operator=True
):
    page.shapes.append(
        across(symbol, a, b, identity, role, include_operator=include_operator)
    )


def add_endpoint(
    page,
    port_id,
    x,
    y,
    begin,
    ports,
    devices,
    by_port,
    terminals,
    strips,
    channels,
    occurrences,
    symbols,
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
    suffix = f" {alias}"
    # Reserve the left navigation letters and ticks even on densely packed
    # A0/A1 rows. On the right, keep the last glyph inside the printed frame.
    at = max(17, x - 39) if begin else x + 3
    available = min(39, page.width - 9 - at)
    endpoint_lines = wrap(tag + suffix, 3, available)
    if len(endpoint_lines) > 2:
        raise ValueError(f"ENDPOINT_TAG_REQUIRES_SHORTER_NAME {port_id}")
    for i, line in enumerate(reversed(endpoint_lines)):
        page.labels.append(Label(at, y + 3 + i * 4.5, line, 3, available))
    sign = -1 if begin else 1
    if device.kind == "terminal":
        return
    incoming = symbols.bindings.get(("device", device.id))
    if incoming and port_id in incoming.ports.values():
        symbol = symbols.definitions[incoming.symbol]
        name = next(name for name, key in incoming.ports.items() if key == port_id)
        anchor = next(pin.at for pin in symbol.pins if pin.id == name)
    else:
        name = "motor" if device.kind == "motor" else "unresolved-endpoint"
        symbol = symbols.definitions[name]
        anchor = symbol.pins[0].at
    if sign < 0 and symbol.id == "motor":
        # The symbol has an integral M. Keep the glyph upright on both sides.
        page.strokes.append(Stroke((x, y), (x - 2.4, y)))
        page.shapes.append(
            symbol.placed(x - 6.5, y, identity=device.id, role="device_endpoint")
        )
    else:
        angle = 180 if sign < 0 else 0
        scale = 0.9
        x_delta, y_delta = symbol.placed(0, 0, rotation=angle, scale=scale).xy(anchor)
        page.shapes.append(
            symbol.placed(
                x - x_delta,
                y - y_delta,
                rotation=angle,
                scale=scale,
                identity=device.id,
                role="device_endpoint",
            )
        )
