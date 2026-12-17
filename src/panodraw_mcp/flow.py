"""Compile connected components into vertical power lanes and control branches.

Graph edges carry the identities of the electrical model. Coordinates are only
assigned after determining topology, parallel paths and shared pole ranks.
"""

from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter

from .model import index
from .scene import Label, Page, Stroke, place_reference
from .symbols import Line, Polyline, Shape, Symbols, across
from .typography import text_width


@dataclass
class Lane:
    top: str
    bottom: str
    series: list
    branches: list
    wires: list


@dataclass(frozen=True)
class InlineLoad:
    """A declared two-pin drawing element, never an electrical short."""

    id: str
    symbol: str
    a: str
    b: str


def lanes(project, wires, *, feeders=(), loads=()):
    """Extract a through path and explicitly identify side contacts at its nodes."""
    ports = index(project, "ports")
    devices = index(project, "devices")
    nodes = {end for wire in wires for end in (wire.a, wire.b)}
    edges = defaultdict(list)
    internal = {}
    open_sides = set()

    def connect(a, b, element=None):
        edges[a].append(b)
        edges[b].append(a)
        if element:
            internal[frozenset((a, b))] = element

    for wire in wires:
        connect(wire.a, wire.b)
    for obj in [*project.terminals, *project.device_paths, *loads]:
        a, b = (obj.a, obj.b) if hasattr(obj, "a") else (obj.inner, obj.outer)
        if a in feeders or b in feeders:
            continue
        if a in nodes and b in nodes:
            connect(a, b, obj)
        elif a in nodes or b in nodes:
            other = b if a in nodes else a
            if not hasattr(obj, "strip") or any(
                other in (w.a, w.b) for w in project.wires
            ):
                raise ValueError(f"FLOW_OPEN_COMPONENT {obj.id}")
            open_sides.add(other)
            # Only the terminal itself extends to the unused side. There is
            # no outgoing wire, potential arrow or fictitious field device.
            connect(a, b, obj)
    while nodes:
        start = min(nodes)
        component = {start}
        queue = deque([start])
        while queue:
            current = queue.popleft()
            for other in edges[current]:
                if other not in component:
                    component.add(other)
                    queue.append(other)
        nodes -= component
        ends = [k for k in component if len(edges[k]) == 1]

        def priority(port):
            if port in feeders:
                return -1
            if port in open_sides:
                return 2.75
            endpoint = ports[port]
            device = devices[endpoint.device]
            if device.kind == "motor" and endpoint.role != "data":
                return 3
            if device.kind == "sensor" or device.kind == "heater":
                return 2.5
            channel = next((ch for ch in project.channels if ch.port == port), None)
            if channel and channel.direction in {"DO", "AO"}:
                return 0.5
            if device.kind == "dc_supply":
                return {"positive": 0, "return": 1.9}.get(endpoint.role, 2.5)
            if device.kind == "supply" and endpoint.role not in {"neutral", "return"}:
                return 0
            if device.kind not in {"supply", "boundary"}:
                return 1.5
            return 2 if endpoint.role in {"neutral", "return"} else 1

        if len(ends) != 2:
            raise ValueError(
                f"FLOW_BRANCH_NEEDS_EXPLICIT_DISTRIBUTION {min(component)}"
            )
        top, bottom = sorted(ends, key=lambda k: (priority(k), k))
        if priority(top) == 3:
            raise ValueError(f"FLOW_SOURCE_MISSING {top}")
        previous = {top: None}
        queue = deque([top])
        while queue:
            current = queue.popleft()
            for other in sorted(edges[current]):
                if other not in previous:
                    previous[other] = current
                    queue.append(other)
        trunk = []
        cursor = bottom
        while cursor:
            trunk.append(cursor)
            cursor = previous[cursor]
        trunk.reverse()
        series = []
        used = set()
        for a, b in zip(trunk, trunk[1:], strict=False):
            key = frozenset((a, b))
            used.add(key)
            if key in internal:
                series.append((internal[key], a, b))
        branches = []
        for i, (_, a, b) in enumerate(series):
            for other in sorted(edges[a]):
                if other in previous and other not in trunk:
                    for tail in sorted(edges[other]):
                        pair = frozenset((other, tail))
                        if pair in internal and b in edges[tail]:
                            branches.append((i, internal[pair], other, tail))
                            used.update(
                                (pair, frozenset((a, other)), frozenset((b, tail)))
                            )
        if {frozenset((a, b)) for a in component for b in edges[a]} != used:
            raise ValueError(f"FLOW_UNSUPPORTED_PARALLEL_TOPOLOGY {top}")
        yield Lane(
            top, bottom, series, branches, [w for w in wires if w.a in component]
        )


def levels(group, symbols):
    """Align common poles even if an earth lane bypasses all switching."""
    graph = {}
    lanes_by_row = []
    for lane in group:
        occurrences = defaultdict(int)
        keys = []
        for obj, _, _ in lane.series:
            if hasattr(obj, "strip"):
                group_id = ("strip", obj.strip)
            elif isinstance(obj, InlineLoad):
                group_id = ("load", obj.id)
            else:
                op = symbols.mechanisms.get(obj.id)
                if op is None:
                    raise ValueError(f"FLOW_UNRESOLVED_MECHANISM {obj.id}")
                group_id = ("operator", op.id)
            rank = (*group_id, occurrences[group_id])
            occurrences[group_id] += 1
            graph.setdefault(rank, set()).update(keys[-1:])
            keys.append(rank)
        lanes_by_row.append(keys)
    depth = {}
    try:
        for key in TopologicalSorter(graph).static_order():
            depth[key] = 1 + max((depth[k] for k in graph[key]), default=0)
    except CycleError as e:
        raise ValueError("FLOW_INCONSISTENT_POLE_SEQUENCE") from e
    return [[depth[key] for key in keys] for keys in lanes_by_row]


def label(page, x, y, value, right=False, terminal_id=None):
    width = text_width(value, 2.5)
    page.labels.append(
        Label(
            x - width if right else x,
            y,
            value,
            2.5,
            width + 0.01,
            terminal_id=terminal_id,
        )
    )


def _zone(project, pages, target):
    dest, u, v = target
    pg = pages[dest - 1]
    columns = project.profile.columns
    col = max(0, min(columns - 1, int((u - 9) * columns / (pg.width - 18))))
    row = max(0, min(4, int((pg.height - 21 - v) * 5 / (pg.height - 60))))
    return f"/{dest}.{chr(65 + row)}{col + project.profile.column_origin}"


def reference(project, pages, source, target, role="R", at=None, suffix=""):
    no, x, y = source
    dest, u, v = target
    pg = pages[no - 1]
    text = f"{role} {_zone(project, pages, target)}{suffix}"
    pg.labels.append(
        Label(
            *(at or place_reference(pg, x, y, text)),
            text,
            2.5,
            52,
            dest,
            (u, v),
            (x, y),
        )
    )


class Flow:
    def __init__(self, p):
        self.p = p
        self.symbols = Symbols(p)
        self.ports = index(p, "ports")
        self.devices = index(p, "devices")
        self.strips = index(p, "strips")
        wired = {port for w in p.wires for port in (w.a, w.b)}
        self.open_sides = {
            pin for t in p.terminals for pin in (t.inner, t.outer)
        } - wired
        self.functions = index(p, "functions")
        self.op_refs = defaultdict(dict)
        self.locations = {}
        self.paths = index(p, "device_paths")
        self.cables = index(p, "cables")
        self.cores = index(p, "cores")
        self.source_refs = defaultdict(list)
        self.drawn_paths = set()
        self.pages = []
        self.width, self.height = p.profile.paper_mm
        self.loads = []
        for (target, owner), binding in self.symbols.bindings.items():
            if target == "device" and binding.symbol in {
                "indicator",
                "braking-resistor",
            }:
                a, b = binding.ports["a"], binding.ports["b"]
                if any(self.ports[pin].role in {"pe", "data"} for pin in (a, b)):
                    raise ValueError(f"FLOW_INVALID_LOAD_PORT {owner}")
                active = {
                    pin
                    for wire in p.wires
                    for pin in (wire.a, wire.b)
                    if self.ports[pin].device == owner
                }
                if not active:
                    continue
                if active != {a, b} or any(
                    {path.a, path.b} & active for path in p.device_paths
                ):
                    raise ValueError(f"FLOW_LOAD_PORTS_INCOMPLETE {owner}")
                self.loads.append(InlineLoad(owner, binding.symbol, a, b))

    def groups(self):
        by_function = defaultdict(list)
        for wire in sorted(self.p.wires, key=lambda w: w.id):
            if wire.medium != "conductor":
                raise ValueError(f"FLOW_UNSUPPORTED_LINK {wire.id}")
            by_function[wire.function].append(wire)
        for fn, wires in sorted(by_function.items()):
            loads = defaultdict(list)
            for lane in lanes(self.p, wires):
                dev = self.devices[self.ports[lane.bottom].device]
                if dev.kind == "motor":
                    loads[dev.id].append(lane)
                else:
                    yield 1, fn, lane.top, [lane], None
            for owner, group in loads.items():
                (motor,) = self.symbols.device_glyphs(owner)
                by_bottom = {lane.bottom: lane for lane in group}
                if set(by_bottom) != set(motor.ports.values()):
                    raise ValueError(f"FLOW_MOTOR_MISSING_PORT {owner}")
                yield (
                    0,
                    fn,
                    owner,
                    [by_bottom[motor.ports[k.id]] for k in motor.symbol.pins],
                    motor,
                )

    def thermal_banks(self, pg, group, rows, positions, top, pitch):
        """Enclose adjacent elements of one mechanism, never a bypassing lane."""
        banks = defaultdict(list)
        axes = sorted(positions[lane.bottom][0] for lane in group)
        for lane, ranks in zip(group, rows, strict=True):
            x = positions[lane.bottom][0]
            for (obj, _, _), rank in zip(lane.series, ranks, strict=True):
                if (
                    hasattr(obj, "strip")
                    or isinstance(obj, InlineLoad)
                    or self.symbols.path(obj).id != "thermal-overload"
                ):
                    continue
                op = self.symbols.mechanisms[obj.id]
                banks[op.id, rank].append((x, obj.id))

        grouped = set()
        for (owner, rank), poles in banks.items():
            left, right = min(poles)[0], max(poles)[0]
            if len(poles) < 2 or len(poles) != sum(left <= x <= right for x in axes):
                continue
            grouped.update(key for _, key in poles)
            half = (right - left) / 2 + 2.4
            housing = Polyline(
                points=((-half, 3), (half, 3), (half, -3), (-half, -3)),
                closed=True,
            )
            pg.shapes.append(
                Shape(
                    ((left + right) / 2, top - pitch * rank),
                    (housing,),
                    symbol="thermal-housing",
                    identity=owner,
                    role="mechanical",
                )
            )
        return grouped

    def component(self, pg, obj, x, y, a, b, positions, tagged, banked=()):
        # The actual entered and exited ports determine orientation.
        positions[a], positions[b] = (x, y + 5), (x, y - 5)
        if isinstance(obj, InlineLoad):
            symbol = self.symbols.definitions[obj.symbol]
            pg.shapes.append(
                across(
                    symbol, positions[obj.a], positions[obj.b], obj.id, "inline-load"
                )
            )
            label(pg, x - 5, y - 1, self.devices[obj.id].tag, True)
            for port, dy in ((a, 3.4), (b, -5.6)):
                pin = self.ports[port]
                label(pg, x + 1.7, y + dy, pin.physical_pin or pin.label)
            return
        if hasattr(obj, "strip"):
            symbol = self.symbols.definitions["terminal"]
            pg.shapes.append(
                across(symbol, positions[a], positions[b], obj.id, "terminal")
            )
            group = ("strip", obj.strip, y)
            caption = self.strips[obj.strip].tag
            terminal_text = caption + ":" + obj.position
            if a in self.open_sides or b in self.open_sides:
                label(
                    pg,
                    x + 1.6,
                    y + (5 if a in self.open_sides else -7),
                    "AÇIK" if self.p.profile.language == "tr" else "OPEN",
                )
            if self.ports[a].role == "pe":
                pg.shapes.append(
                    self.symbols.definitions["earth"].placed(
                        x + 7, y, rotation=90, identity=obj.id, role="earth"
                    )
                )
                pg.shapes.append(
                    Shape(
                        (x, y),
                        (Line(a=(0.92, 0), b=(4, 0)),),
                        symbol="earth-link",
                        identity=obj.id,
                        role="earth",
                    )
                )
                label(pg, x + 10, y - 1, terminal_text, terminal_id=obj.id)
            else:
                # On 12 mm motor pitch reserve 1 mm on either terminal
                # for its circle, plus clearance for adjacent PDF hit boxes.
                if text_width(terminal_text, 2.5) > 9.4:
                    label(pg, x + 1.6, y + 1, caption, terminal_id=obj.id)
                    label(pg, x + 1.6, y - 3.5, obj.position, terminal_id=obj.id)
                else:
                    label(pg, x + 1.35, y - 1, terminal_text, terminal_id=obj.id)
        else:
            symbol = self.symbols.path(obj)
            op = self.symbols.mechanisms.get(obj.id)
            if not op:
                raise ValueError(f"FLOW_UNRESOLVED_MECHANISM {obj.id}")
            caption = self.devices[op.device].tag
            # Only mechanically linked main poles share an anchor. A coil and
            # auxiliary contacts may be side by side at exactly the same y.
            group = ("operator", op.id, y, None if obj.id in op.main else obj.id)
            pg.shapes.append(
                across(
                    symbol,
                    positions[obj.a],
                    positions[obj.b],
                    obj.id,
                    obj.kind,
                    include_operator=(
                        obj.id not in banked
                        if symbol.id == "thermal-overload"
                        else group not in tagged
                    ),
                )
            )
            if group in tagged and op.kind in {
                "coil",
                "breaker",
                "motor_protection",
                "rotary",
                "switch",
            }:
                last = tagged[group]
                pg.shapes.append(
                    Shape(
                        (last, y),
                        (Line(a=(1.5, 0), b=(x - last - 1.5, 0), pen="mechanical"),),
                        symbol="coupling",
                        identity=op.id,
                        role="mechanical",
                    )
                )
            self.drawn_paths.add(obj.id)
            self.locations[obj.id] = (pg.ordinal, x, y)
            self.op_refs[op.id][obj.id] = tagged.setdefault(
                ("anchor", group), (pg.ordinal, x, y)
            )
            offsets = (1.6, -4.2) if obj.kind.startswith("normally") else (3.4, -5.6)
            if obj.id in banked:
                offsets = (4.4, -6.6)
            for port, dy in zip((a, b), offsets, strict=True):
                pin = self.ports[port]
                offset = (
                    5.3
                    if op.kind in {"pushbutton", "emergency_stop"}
                    else 5.7
                    if symbol.id == "rotary-disconnector"
                    else 3.5
                    if obj.kind.startswith("normally")
                    else 1.7
                )
                label(pg, x + offset, y + dy, pin.physical_pin or pin.label)
        if group not in tagged and not hasattr(obj, "strip"):
            label(pg, x - 6, y - 1, caption, True)
        tagged[group] = x

    def endpoint(self, pg, port, x, y):
        if port in self.open_sides:
            return
        pin = self.ports[port]
        self.source_refs[port].append((pg.ordinal, x, y))
        if port in self.rail_levels:
            return
        # Offsetting the return arrow must never move its electrical endpoint.
        if y < pg.height / 2:
            y -= 2.6
        pg.shapes.append(
            Shape(
                (x, y),
                (
                    Line(a=(-1.8, 2.6), b=(1.8, 2.6)),
                    Line(a=(-1.8, 2.6), b=(0, 0)),
                    Line(a=(1.8, 2.6), b=(0, 0)),
                ),
                symbol="potential",
                identity=port,
                role="source",
            )
        )
        name = self.source_label(pin)
        label(
            pg,
            x - text_width(name, 2.5) / 2,
            y + 4 if y > pg.height / 2 else y - 4,
            name,
        )

    def source_label(self, pin):
        return f"{self.devices[pin.device].tag}:{pin.physical_pin or pin.label}"

    def plan_rails(self, groups):
        repeated = defaultdict(list)
        for group, motor, _ in groups:
            for lane in group:
                repeated[lane.top].append(True)
                if not motor:
                    repeated[lane.bottom].append(False)
        self.rail_levels = {}
        above, below = 0, 0
        for key, at_top in sorted(repeated.items()):
            if len(at_top) < 2:
                continue
            if len(set(at_top)) != 1:
                raise ValueError(f"FLOW_RAIL_DIRECTION {key}")
            if at_top[0]:
                self.rail_levels[key] = self.height - 41 - above
                above += 5
            else:
                self.rail_levels[key] = 43 + below
                below += 5
        self.top = self.height - 44 - above
        self.bottom = 47 + below

    def draw_rails(self, pg, *, heads=None):
        # A potential rail is a repeated physical source port, never a guessed
        # connection between ports which merely have the same printed label.
        for key, y in self.rail_levels.items():
            points = sorted(
                (x, v) for n, x, v in self.source_refs[key] if n == pg.ordinal
            )
            first = (
                min(
                    x
                    for port in self.rail_levels
                    for n, x, _ in self.source_refs[port]
                    if n == pg.ordinal
                )
                - 6
            )
            pin = self.ports[key]
            name = self.source_label(pin)
            head = (heads or {}).get(key)
            if head and (head[0] != points[0][0] or head[1] <= y):
                raise ValueError(f"FLOW_DISTRIBUTION_MISALIGNED {key}")
            if not head:
                label(pg, first - 2, y - 1, name, True)
            for i, (x, v) in enumerate(points):
                # Anchor at the tap for exact endpoint identity. A sheet can be
                # wider than the 200 mm local coordinate range of a glyph.
                start = (0, head[1] - y) if head and i == 0 else (first - x, 0)
                scale = 1
                while max(abs(start[0]), abs(start[1]), abs(v - y)) > 200 * scale:
                    scale *= 2
                pg.shapes.append(
                    Shape(
                        (x, y),
                        (
                            Line(a=(start[0] / scale, start[1] / scale), b=(0, 0)),
                            Line(a=(0, 0), b=(0, (v - y) / scale)),
                        ),
                        scale=scale,
                        symbol="potential-rail",
                        identity=key,
                        role="supply",
                    )
                )
                pg.junctions.append((x, y))
                first = x

    def draw(self, pg, group, motor, left):
        rows = levels(group, self.symbols)
        depth = max((max(row, default=0) for row in rows), default=0)
        top = self.top
        end = max(73 if motor else self.bottom, self.clearance + (25 if motor else 7))
        pitch = (top - end) / (depth + 1)
        if pitch < 14:
            raise ValueError(f"FLOW_VERTICAL_SPACE {pg.family}")
        positions = {}
        tagged = {}
        if motor:
            pins = motor.symbol.pins
            origin = left - min(pin.at[0] for pin in pins)
            owner = self.ports[group[0].bottom].device
            shape = motor.symbol.placed(origin, end - 16, identity=owner, role="motor")
            pg.shapes.append(shape)
            label(pg, origin - 10, end - 17, self.devices[owner].tag, True)
            for pin in pins:
                port = motor.ports[pin.id]
                x, y = positions[port] = shape.xy(pin.at)
                label(
                    pg,
                    x + 1.6,
                    y,
                    self.ports[port].physical_pin or self.ports[port].label,
                )
        banked = (
            self.thermal_banks(pg, group, rows, positions, top, pitch) if motor else ()
        )
        for lane, ranks in zip(group, rows, strict=True):
            x = positions[lane.bottom][0] if motor else left
            positions[lane.top] = (x, top)
            self.endpoint(pg, lane.top, x, top)
            if not motor:
                positions[lane.bottom] = (x, end)
                self.endpoint(pg, lane.bottom, x, end)
            for (obj, a, b), row in zip(lane.series, ranks, strict=True):
                self.component(
                    pg, obj, x, top - pitch * row, a, b, positions, tagged, banked
                )
            offsets = defaultdict(int)
            for idx, obj, a, b in lane.branches:
                offsets[idx] += 1
                self.component(
                    pg,
                    obj,
                    x + 36 * offsets[idx],
                    top - pitch * ranks[idx],
                    a,
                    b,
                    positions,
                    tagged,
                )
                if offsets[idx] == 1:
                    for port in lane.series[idx][1:]:
                        pg.junctions.append(positions[port])
            self.wire_labels(pg, lane, positions)

    def wire_labels(self, pg, lane, positions):
        for wire in lane.wires:
            a, b = positions[wire.a], positions[wire.b]
            if a[0] != b[0] and a[1] != b[1]:
                raise ValueError(f"FLOW_NEEDS_ROUTE {wire.id}")
            pg.strokes.append(
                Stroke(
                    a,
                    b,
                    "link" if wire.medium == "cable_link" else "wire",
                    wire.id,
                    wire.a,
                    wire.b,
                    cabled=bool(wire.cable and wire.medium == "conductor"),
                )
            )
            if wire.cable and a[0] == b[0]:
                name = self.cables[wire.cable].tag
                core = self.cores[wire.core].label if wire.core else None
                mid = (a[1] + b[1]) / 2
                dx = 9 if abs(a[1] - b[1]) < 7 else 1.6
                label(pg, a[0] + dx, mid - 1, core or name)
                if core and not any(
                    t.text == name and abs(t.y - mid) < 2 for t in pg.labels
                ):
                    margin = max(6, 3 + text_width(wire.number or "", 2.5))
                    label(pg, a[0] - margin, mid - 1, name, True)
            if wire.number:
                if a[0] == b[0]:
                    extent = text_width(wire.number, 2.5)
                    if extent + 0.8 <= abs(a[1] - b[1]):
                        pg.labels.append(
                            Label(
                                a[0] - 1.75,
                                (a[1] + b[1] - extent) / 2,
                                wire.number,
                                2.5,
                                extent + 0.01,
                                rotation=90,
                            )
                        )
                    else:
                        label(pg, a[0] - 1.7, (a[1] + b[1]) / 2 - 1, wire.number, True)
                else:
                    label(pg, (a[0] + b[0]) / 2, a[1] + 1, wire.number)

    def contact_images(self):
        """Mirror actual contact paths beside their operating mechanism."""
        mirrored = set()
        backlinks = []
        for op in self.p.coupling.mechanisms:
            if op.coil:
                origin = self.locations[op.coil]
                contacts = op.main + op.auxiliary
            elif op.kind == "thermal" and op.main and op.auxiliary:
                # A distributed set of main poles needs all occurrence links.
                rows = {(n, y) for n, _, y in (self.locations[k] for k in op.main)}
                if len(rows) != 1:
                    continue
                origin = self.op_refs[op.id][op.main[0]]
                contacts = op.auxiliary
            else:
                continue
            mirrored.add(op.id)
            no, x, y = origin
            pg = self.pages[no - 1]
            linked = set()
            for i, key in enumerate(contacts):
                path = self.paths[key]
                if op.coil:
                    row = y + ((len(contacts) - 1) / 2 - i) * 5.6
                    tip = x + 23
                    link_at = (tip + 15, row - 1)
                else:
                    row = y - 6 - i * 11.2
                    tip = x - 16
                    link_at = (tip - 6, row - 6.6)
                kind = "no-contact" if path.kind == "normally_open" else "nc-contact"
                pg.shapes.append(
                    self.symbols.definitions[kind].placed(
                        tip, row, identity=key, role="contact-image"
                    )
                )
                left, right = self.ports[path.a], self.ports[path.b]
                label(pg, tip - 5, row - 1, left.physical_pin or left.label, True)
                label(pg, tip + 5, row - 1, right.physical_pin or right.label)
                dest = self.op_refs[op.id][key]
                if dest == origin:
                    raise ValueError(f"FLOW_SELF_REFERENCE {key}")
                if dest not in linked:
                    reference(self.p, self.pages, origin, dest, at=link_at)
                    backlinks.append((dest, origin))
                    linked.add(dest)
        # Reserve all mirror symbols and captions before searching for free space.
        for dest, origin in backlinks:
            reference(self.p, self.pages, dest, origin)
        return mirrored

    def starter_pages(self):
        from .document import title_area

        title_left, _, title_top = title_area(self.width)
        family = None
        cursor = 0
        plans = []
        for _, fn, _, group, motor in sorted(self.groups(), key=lambda g: g[:3]):
            function = self.functions[fn]
            demand = 60 + max(
                12 * len(group), 36 * max(len(lane.branches) for lane in group)
            )
            # A4 has insufficient vertical length for a second full-height lane
            # over the title block. Reserve the actual title area on that side.
            limit = self.width - 12
            if (
                self.height < 250
                and cursor
                and cursor
                + 30
                + max(12 * len(group), 36 * max(len(lane.branches) for lane in group))
                > title_left
            ):
                limit = title_left
            if family != function.family or cursor + demand > limit:
                cursor = 15
                family = function.family
                plans.append([])
                self.pages.append(
                    Page(
                        len(self.pages) + 1,
                        family,
                        function.title,
                        self.width,
                        self.height,
                        composed=True,
                    )
                )
            if cursor + demand > self.width - 12:
                raise ValueError(f"FLOW_HORIZONTAL_SPACE {fn}")
            plans[-1].append((group, motor, cursor + 30))
            cursor += demand
        for page, groups in zip(self.pages, plans, strict=True):
            self.plan_rails(groups)
            self.clearance = (
                title_top
                if any(
                    left + max(12 * len(group), 60) > title_left
                    for group, _, left in groups
                )
                else 0
            )
            if self.clearance:
                self.rail_levels = {
                    key: y + 23 if y < self.height / 2 else y
                    for key, y in self.rail_levels.items()
                }
                self.bottom += 23
            for group, motor, left in groups:
                self.draw(page, group, motor, left)
            self.draw_rails(page)

    def wire_references(self):
        # Printed links between the same sheets must identify the port even
        # when two destinations straddle a grid boundary.
        groups = defaultdict(list)
        for pin, locations in self.source_refs.items():
            first = {}
            for point in locations:
                first.setdefault(point[0], point)
            ends = list(first.values())
            for a, b in zip(ends, ends[1:], strict=False):
                for origin, target in ((a, b), (b, a)):
                    groups[origin[0], target[0]].append((pin, origin, target))
        for entries in groups.values():
            captions = []
            for key, _, _ in entries:
                port = self.ports[key]
                owner = self.devices[port.device]
                name = port.physical_pin or port.label
                captions.append(
                    (
                        name,
                        f"{owner.tag}:{name}",
                        f"{owner.enclosure}/{owner.tag}:{name}",
                        key,
                    )
                )
            names = next(
                column
                for column in zip(*captions, strict=True)
                if len(set(column)) == len(entries)
            )
            for (_, origin, target), name in zip(entries, names, strict=True):
                suffix = f" {name}" if len(entries) > 1 else ""
                reference(self.p, self.pages, origin, target, "W", suffix=suffix)

    def compile(self):
        from .assemblies import MachinePages, needs_modules, shared_feeders
        from .document import decorate, flag_untraced_pe, name_sheets
        from .iec import open_pe_paths

        if self.p.diagrams:
            raise ValueError("FLOW_CONFLICTING_MANUAL_DIAGRAM")
        feeders = shared_feeders(self)
        mixed = bool(feeders) or needs_modules(self.p)
        if mixed:
            machine = MachinePages(self, feeders)
            machine.run()
        else:
            self.starter_pages()
        for page in self.pages:
            # A dot belongs only at a shared physical port or a supply rail tap.
            ports = Counter(
                (pin, xy)
                for s in page.strokes
                if s.kind == "wire"
                for pin, xy in ((s.start, s.a), (s.end, s.b))
            )
            taps = {
                shape.xy(shape.parts[-1].a)
                for shape in page.shapes
                if shape.role == "supply" and shape.symbol == "potential-rail"
            }
            branches = {xy for (_, xy), count in ports.items() if count > 1}
            if Counter(page.junctions) != Counter(taps | branches):
                raise ValueError(f"FLOW_JUNCTION_MISMATCH {page.ordinal}")
        if mixed:
            machine.references()
        self.wire_references()
        supplied = {
            wire.identity
            for pg in self.pages
            for wire in pg.strokes
            if wire.kind in {"wire", "link"}
        }
        if supplied != {w.id for w in self.p.wires}:
            raise ValueError("FLOW_WIRE_COVERAGE")
        missing = {p.id for p in self.p.device_paths} - self.drawn_paths
        if missing:
            raise ValueError("FLOW_UNDRAWN_PATHS " + " ".join(sorted(missing)))
        mirrored = self.contact_images()
        for op_id, entries in self.op_refs.items():
            if op_id in mirrored:
                continue
            refs = sorted(set(entries.values()))
            for occurrence in refs[1:]:
                if occurrence[0] != refs[0][0]:
                    reference(self.p, self.pages, refs[0], occurrence)
                    reference(self.p, self.pages, occurrence, refs[0])
        pending = {
            key: group["ports"][0]
            for group in open_pe_paths(self.p)
            for key in group["wires"]
        }
        owners = {w.id: w.function for w in self.p.wires}
        for pg in self.pages:
            pg.function_ids = tuple(
                dict.fromkeys(
                    owners[s.identity] for s in pg.strokes if s.kind in {"wire", "link"}
                )
            )
            if not pg.function_ids:
                raise ValueError(f"FLOW_MISSING_FUNCTION {pg.ordinal}")
        name_sheets(
            self.pages,
            [[self.functions[k].title for k in pg.function_ids] for pg in self.pages],
        )
        for pg in self.pages:
            decorate(self.p, pg, len(self.pages))
            flag_untraced_pe(self.p, pg, pending)
        return self.pages
