"""Arrange mixed machine functions from port ownership, never from drawing recipes."""

from collections import Counter, defaultdict
from dataclasses import replace
from itertools import groupby, pairwise
from math import ceil

from .flow import Lane, label, lanes, levels, reference
from .scene import Page
from .symbols import Line, Polyline, Shape, Symbol, builtin_symbols
from .typography import fit, text_width


def spread_motor(glyph, pitch):
    """Extend only the stock motor's lead-in strokes. Never scale the motor body."""
    symbol = glyph.symbol
    if symbol.family != "motor" or builtin_symbols().get(symbol.id) != symbol:
        return glyph
    xs = [p.at[0] for p in symbol.pins]
    if len(xs) < 2 or min(b - a for a, b in pairwise(xs)) >= pitch:
        return glyph
    phases = [p for p in symbol.pins if "pe" not in p.roles]
    # Keep the winding centred under the phase group, with PE on its own axis.
    axis = {
        pin.at: (i - (len(phases) - 1) / 2) * pitch for i, pin in enumerate(symbol.pins)
    }
    parts = []
    for part in symbol.geometry:
        if isinstance(part, Polyline) and part.points[0] in axis:
            a, b, *rest = part.points
            x = axis[a]
            part = Polyline(points=((x, a[1]), (x, b[1]), *rest), closed=part.closed)
        parts.append(part)
    pins = tuple(
        p.model_copy(update={"at": (axis[p.at], p.at[1])}) for p in symbol.pins
    )
    updated = Symbol.model_validate(
        {**symbol.model_dump(), "pins": pins, "geometry": tuple(parts)}
    )
    return replace(glyph, symbol=updated)


def needs_modules(p):
    internal = {end for t in p.terminals for end in (t.inner, t.outer)}
    internal.update(end for path in p.device_paths for end in (path.a, path.b))
    kinds = {dev.id: dev.kind for dev in p.devices}
    return bool(
        p.network_segments
        or p.channels
        or any(
            port.id not in internal
            and kinds[port.device] not in {"supply", "boundary", "motor"}
            for port in p.ports
        )
    )


def is_source(f, key):
    pin = f.ports[key]
    kind = f.devices[pin.device].kind
    return kind in {"supply", "boundary"} or (
        kind == "dc_supply" and pin.role in {"positive", "return"}
    )


def shared_feeders(f):
    """Find source → feedthrough or protective pole → multiple outgoing leads.

    The incoming wire and component must occur once. Shared labels or potential
    names alone never authorize a branch or a change in terminal capacity.
    """
    adjacent = defaultdict(list)
    for w in f.p.wires:
        if w.medium == "conductor":
            adjacent[w.a].append((w, w.b))
            adjacent[w.b].append((w, w.a))
    feeders = {}
    through = {}
    for obj in [*f.p.terminals, *f.p.device_paths]:
        if hasattr(obj, "strip"):
            a, b = obj.inner, obj.outer
        elif obj.kind == "breaker":
            a, b = obj.a, obj.b
        else:
            continue
        through[a], through[b] = (obj, b), (obj, a)
    for tap, leads in adjacent.items():
        if tap not in through or len(leads) < 2:
            continue
        # Walk towards the source along actual wires and through contacts.
        # Stop at a second fork, a cycle, or an intervening function boundary.
        cursor = tap
        seen, series, wires = set(), [], []
        while cursor in through and cursor not in seen:
            seen.add(cursor)
            obj, entry = through[cursor]
            if len(adjacent[entry]) != 1:
                break
            ((wire, origin),) = adjacent[entry]
            if wires and wires[-1].function != wire.function:
                break
            wires.append(wire)
            series.append((obj, entry, cursor))
            if is_source(f, origin):
                if any(w.function == wire.function for w, _ in leads) and not any(
                    w.id != wire.id and w.function == wire.function
                    for w, _ in adjacent[origin]
                ):
                    feeders[tap] = Lane(origin, tap, series[::-1], [], wires[::-1])
                break
            if len(adjacent[origin]) != 1:
                break
            cursor = origin
    return feeders


def split_leads(f, wires, feeders):
    """Partition a function at physical distribution points, preserving each lead."""
    upstream = {w.id for feed in feeders.values() for w in feed.wires}
    pending = {w.id: w for w in wires if w.id not in upstream}
    shared = set(feeders)
    attached = defaultdict(list)
    for w in pending.values():
        for key in (w.a, w.b):
            attached[key].append(w.id)
            if is_source(f, key):
                shared.add(key)
    partner = {}
    for item in [*f.p.terminals, *f.p.device_paths, *f.loads]:
        a, b = (item.inner, item.outer) if hasattr(item, "strip") else (item.a, item.b)
        if not {a, b} & shared:
            partner[a], partner[b] = b, a
    while pending:
        todo = [next(iter(pending))]
        group = []
        while todo:
            w = pending.pop(todo.pop(), None)
            if w is None:
                continue
            group.append(w)
            for key in (w.a, w.b):
                if key not in shared:
                    todo.extend(attached[key])
                    if key in partner:
                        todo.extend(attached[partner[key]])
        yield from lanes(f.p, group, feeders=feeders, loads=f.loads)


class MachinePages:
    """Independent functions share one set of path symbols, wires and references."""

    def __init__(self, flow, feeders):
        self.f = flow
        self.feeders = feeders
        self.hosted = set()
        self.channels = {c.port: c for c in flow.p.channels}
        self.segments = {w: s for s in flow.p.network_segments for w in s.wires}
        self.axis_kinds = {
            x.id: x.kind for r in getattr(flow.p, "automation", ()) for x in r.axes
        }
        self.by_device = defaultdict(list)
        self.device_refs = defaultdict(dict)
        for port in flow.p.ports:
            self.by_device[port.device].append(port)

    def device(self, pin):
        return self.f.devices[self.f.ports[pin].device]

    def sets(self):
        f = self.f
        functions = defaultdict(list)
        for w in sorted(f.p.wires, key=lambda w: w.id):
            functions[w.function].append(w)

        def sheet_order(fn):
            # Keep each declared power pair together. Gather connector links
            # after conductive groups so encoder sheets can share space.
            if getattr(f.p, "automation", ()):
                family = f.functions[fn].family
                return {"drive_power": 0, "dc_consumers": 1, "network": 3}.get(
                    family, 2
                ), fn
            return 0, fn

        for fn in sorted(functions, key=sheet_order):
            wires = functions[fn]
            motor_lanes = defaultdict(dict)
            others = []
            directions = {}

            def rank(lane):
                if any(
                    k in self.channels and self.channels[k].direction in {"DO", "AO"}
                    for k in (lane.top, lane.bottom)
                ):
                    return 0
                if any(
                    f.ports[k].role in {"line", "positive"}
                    for k in (lane.top, lane.bottom)
                ):
                    return 1
                return 2

            # Determine the direction from a sourcing channel or the positive
            # conductor, not the incidental lexical order of the return port.
            taps = {
                key: self.feeders[key]
                for wire in wires
                for key in (wire.a, wire.b)
                if key in self.feeders
            }
            for lane in sorted(split_leads(f, wires, taps), key=rank):
                ends = (self.device(lane.top).id, self.device(lane.bottom).id)
                pair = frozenset(ends)
                if directions.setdefault(pair, ends) != ends and not lane.branches:
                    lane.top, lane.bottom = lane.bottom, lane.top
                    lane.series = [(obj, b, a) for obj, a, b in reversed(lane.series)]
                owner = self.device(lane.bottom)
                if owner.kind == "motor" and f.ports[lane.bottom].role != "data":
                    motor_lanes[owner.id][lane.bottom] = lane
                else:
                    others.append(lane)
            for owner, members in motor_lanes.items():
                (motor,) = f.symbols.device_glyphs(owner)
                if set(members) != set(motor.ports.values()):
                    raise ValueError(f"FLOW_MOTOR_MISSING_PORT {owner}")
                yield (
                    fn,
                    [members[motor.ports[pin.id]] for pin in motor.symbol.pins],
                    motor,
                )
            if others:
                order = {w.id: i for i, w in enumerate(wires)}
                others.sort(key=lambda lane: min(order[w.id] for w in lane.wires))
                yield fn, others, None

    def axis(self, group, motor):
        if motor:
            xs = [pin.at[0] for pin in motor.symbol.pins]
            return [x - min(xs) for x in xs]
        axes = [0]
        for a, b in zip(group, group[1:], strict=False):
            same = all(
                self.device(getattr(a, side)).id == self.device(getattr(b, side)).id
                for side in ("top", "bottom")
            )
            coil = any(getattr(path, "kind", None) == "coil" for path, _, _ in a.series)
            space = (
                77
                if coil or a.branches
                else 19
                if same and len(group) == 2
                else 27
                if same
                else 57
            )
            axes.append(axes[-1] + space)
        return axes

    def blocks(self, pg, items, y, sign):
        f = self.f

        def bank(item):
            pin, _ = item
            return (
                None
                if pin in f.rail_levels or pin in self.feeders or pin in f.open_sides
                else self.device(pin).id
            )

        for owner, parts in groupby(items, key=bank):
            if owner is None:
                for pin, x in parts:
                    f.endpoint(pg, pin, x, y)
                    if pin in self.feeders or pin in f.open_sides:
                        # An open side has no destination. A feeder already has a W continuation.
                        continue
                    device = self.device(pin)
                    self.device_refs[device.id].setdefault(
                        pg.ordinal, (pg.ordinal, x, y)
                    )
                continue
            ports = list(parts)
            device = f.devices[owner]
            x0 = ports[0][1]
            width = ports[-1][1] - x0
            center = y + sign * 11
            # Pin rail at the actual wire ends. Identification and function above it.
            before = next((x for pin, x in items if x > x0 + width), None)
            after = next((x for pin, x in reversed(items) if x < x0), None)
            name_width = max(text_width(v, 2.5) for v in (device.tag, device.enclosure))
            inset = max(11, (name_width + 16 - width) / 2)
            left = min(inset, (x0 - after) / 2 - 1) if after is not None else inset
            right = (
                min(inset, (before - x0 - width) / 2 - 1)
                if before is not None
                else inset
            )
            outline = Polyline(
                points=(
                    (-left, -11),
                    (width + right, -11),
                    (width + right, 11),
                    (-left, 11),
                ),
                closed=True,
            )
            bar = Line(a=(-left, -sign * 4), b=(width + right, -sign * 4))
            pg.shapes.append(
                Shape(
                    (x0, center),
                    (outline, bar),
                    symbol="port-bank",
                    identity=owner,
                    role="feedback" if device.kind == "motor" else device.kind,
                )
            )
            label(pg, x0 - left + 1.5, center + sign * 6 - 1, device.tag)
            label(pg, x0 - left + 1.5, center + sign * 1 - 1, device.enclosure)
            # A motor feedback port denotes the connector, not another motor body.
            icon = None
            if device.kind == "drive":
                icon = self.axis_kinds.get(owner) or (
                    "servo"
                    if any(
                        p.interface == "feedback_drive" for p in self.by_device[owner]
                    )
                    else "vfd"
                )
            elif device.kind == "sensor":
                icon = "sensor"
            elif device.kind == "heater":
                icon = "heater"
            elif device.kind == "dc_supply":
                icon = "dc-supply"
            if icon:
                pg.shapes.append(
                    f.symbols.definitions[icon].placed(
                        x0 + width + right - 6.5,
                        center + sign * 3.5,
                        scale=0.60,
                        identity=owner,
                        role="function",
                    )
                )
            available = width + left + right - 29
            if device.description and text_width(device.description, 2.5) < available:
                label(pg, x0 - left + 15, center + sign * 4 - 1, device.description)
            # A drive or two-terminal load may be split across banks on
            # the same sheet. Preserve each location for reciprocal references.
            key = (
                (pg.ordinal, x0, y) if device.kind in {"drive", "load"} else pg.ordinal
            )
            self.device_refs[owner].setdefault(key, (pg.ordinal, x0, y))
            for pin, x in ports:
                port = f.ports[pin]
                ch = self.channels.get(pin)
                name = port.physical_pin or port.label
                # The pin number is not a PLC channel number. Print the
                # electrical pin inside the bank and logical identities outside.
                if ch:
                    logical = ch.id if ch.id.startswith(ch.direction) else ch.direction
                    annotations = []
                    if name != logical and not (
                        logical == ch.direction and name.startswith(ch.direction)
                    ):
                        annotations.append(logical)
                    if ch.address and ch.address not in (name, logical):
                        annotations.append(ch.address)
                    for i, value in enumerate(annotations):
                        label(pg, x + 3, y - sign * (8 + i * 5) - 1, value)
                # A motor pin bank may abut a separate PE block. Keep the
                # caption inside its own border, without moving the pin.
                length = text_width(name, 2.5)
                start, stop = x0 - left + 1, x0 + width + right - length - 1
                if stop < start:
                    raise ValueError(f"FLOW_PIN_LABEL_TOO_WIDE {pin}")
                label(
                    pg, min(stop, max(start, x - length / 2)), y + sign * 3.5 - 1, name
                )
                if is_source(f, pin):
                    f.source_refs[pin].append((pg.ordinal, x, y))

    def draw(self, pg, left, fn, group, motor, axes):
        f = self.f
        top = f.height - 64
        end = 95 if not motor else 92
        xs = [left + dx for dx in axes]
        pos = {}
        tagged = {}
        levels_by_lane = levels(group, f.symbols)
        depth = max(max(ranks, default=0) for ranks in levels_by_lane)
        if f.height < 250:
            from .document import title_area

            top = f.height - 50
            title_left, _, clearance = title_area(f.width)
            end = 62 if max(xs) + 13 < title_left else clearance + 25
        # Keep the rail fan-out outside all other devices and channel labels.
        if self.high:
            clearance = 5 if all(lane.top in f.rail_levels for lane in group) else 26
            top = min(top, min(self.high) - clearance)
        if self.low:
            clearance = 5 if all(lane.bottom in f.rail_levels for lane in group) else 26
            end = max(end, max(self.low) + clearance)
        compact_return = (
            not self.low
            and top - end < 14 * (depth + 1)
            and end == 62
            and all(
                self.device(lane.bottom).kind in {"supply", "boundary"}
                for lane in group
            )
        )
        if compact_return:
            end = 48
        pitch = (top - end) / (depth + 1)
        if pitch < 14:
            raise ValueError(f"FLOW_VERTICAL_SPACE {fn}")
        heading = fit(f.functions[fn].title, 2.5, f.width - 62)
        label(pg, left - 13, f.height - 25, heading)
        for lane, x in zip(group, xs, strict=True):
            pos[lane.top] = (x, top)
            pos[lane.bottom] = (x, end)
        self.blocks(
            pg, [(lane.top, x) for lane, x in zip(group, xs, strict=True)], top, 1
        )
        if motor:
            owner = self.device(group[0].bottom)
            first = motor.symbol.pins[0]
            origin = left - first.at[0]
            body = motor.symbol.placed(
                origin, end - first.at[1], identity=owner.id, role="motor"
            )
            pg.shapes.append(body)
            self.device_refs[owner.id][pg.ordinal] = (
                pg.ordinal,
                origin,
                body.origin[1],
            )
            label(pg, origin - 10, body.origin[1] - 1, owner.tag, True)
            for pin in motor.symbol.pins:
                key = motor.ports[pin.id]
                x, y = pos[key] = body.xy(pin.at)
                label(pg, x + 1.6, y, f.ports[key].physical_pin or f.ports[key].label)
        elif compact_return:
            for lane, x in zip(group, xs, strict=True):
                f.endpoint(pg, lane.bottom, x, end)
        else:
            self.blocks(
                pg,
                [(lane.bottom, x) for lane, x in zip(group, xs, strict=True)],
                end,
                -1,
            )
        banked = f.thermal_banks(pg, group, levels_by_lane, pos, top, pitch)
        for lane, x, ranks in zip(group, xs, levels_by_lane, strict=True):
            # One physical supply pin can feed multiple drops in this group.
            # Its plotted connection is the tap in this lane.
            pos[lane.top] = (x, top)
            if not motor:
                pos[lane.bottom] = (x, end)
            for (obj, a, b), rank in zip(lane.series, ranks, strict=True):
                f.component(pg, obj, x, top - pitch * rank, a, b, pos, tagged, banked)
            offsets = defaultdict(int)
            for idx, obj, a, b in lane.branches:
                offsets[idx] += 1
                f.component(
                    pg,
                    obj,
                    x + 36 * offsets[idx],
                    top - pitch * ranks[idx],
                    a,
                    b,
                    pos,
                    tagged,
                )
                if offsets[idx] == 1:
                    pg.junctions.extend(pos[k] for k in lane.series[idx][1:])
            f.wire_labels(pg, lane, pos)
            for wire in lane.wires:
                if wire.id in self.segments:
                    segment = self.segments[wire.id]
                    caption = {
                        "motor_feedback": "ENC",
                        "ethercat": "EtherCAT",
                        "ethernet": "Ethernet",
                    }
                    label(
                        pg,
                        x + 3,
                        (top + end) / 2 + 6,
                        caption.get(segment.protocol, segment.protocol.upper()),
                    )

    def incoming(self, pg, plan):
        f = self.f
        heads, tagged = {}, {}
        # Host the feed at the leftmost tap on the page containing its
        # own function, regardless of which downstream function sorts first.
        on_page = {(fn, lane.top) for _, fn, group, _, _ in plan for lane in group}
        for left, _, group, _, axes in plan:
            for lane, dx in zip(group, axes, strict=True):
                key = lane.top
                feed = self.feeders.get(key)
                if (
                    not feed
                    or (feed.wires[0].function, key) not in on_page
                    or key in self.hosted
                ):
                    continue
                # Draw the unique feed-through chain once, above the first
                # outgoing tap. More pages use linked source arrows.
                self.hosted.add(key)
                x = left + dx
                top = f.height - 38
                f.rail_levels.setdefault(key, top - 28)
                pos = {feed.top: (x, top)}
                f.endpoint(pg, feed.top, x, top)
                for index, (obj, a, b) in enumerate(feed.series):
                    f.component(pg, obj, x, top - 17 - 21 * index, a, b, pos, tagged)
                f.wire_labels(pg, feed, pos)
                heads[key] = pos[key]
        return heads

    def references(self):
        # A route can be shared by several poles. The target is still a
        # specific physical port, so keep every W continuation independent.
        f = self.f
        for owner, by_page in self.device_refs.items():
            if f.devices[owner].kind in {"supply", "boundary"}:
                continue
            refs = list(by_page.values())
            for a, b in zip(refs, refs[1:], strict=False):
                reference(f.p, f.pages, a, b, "D")
                reference(f.p, f.pages, b, a, "D")

    def space_continuations(self, plans):
        """Use spare sheet width for repeated poles before placing wires and links."""
        f = self.f
        counts = Counter(
            key
            for plan in plans
            for key in {
                p
                for _, _, group, _, _ in plan
                for lane in group
                for p in (lane.top, lane.bottom)
            }
        )
        column = f.p.profile.columns - 1 + f.p.profile.column_origin
        for plan in plans:
            # Each group owns the gap to its right. Never move the following group
            # or displace a compact circuit above the title block.
            for i, (left, fn, group, motor, axes) in enumerate(plan):
                if not motor:
                    continue
                sources = [f.ports[lane.top] for lane in group if counts[lane.top] > 1]
                if len(sources) < 2:
                    continue
                right = plan[i + 1][0] - 57 if i + 1 < len(plan) else f.width - 54
                if f.height < 250:
                    from .document import title_area

                    title_left, _, _ = title_area(f.width)
                    if left + max(axes) + 13 < title_left:
                        right = min(right, title_left - 14)
                # Retain clearance for the next wire number and both ink margins.
                desired = ceil(
                    max(
                        text_width(
                            f"W /{len(plans)}.D{column} {p.physical_pin or p.label}",
                            2.5,
                        )
                        for p in sources
                    )
                    + 7
                )
                pitch = min(desired, (right - left) // (len(axes) - 1))
                if pitch * (len(axes) - 1) <= max(axes):
                    continue
                motor = spread_motor(motor, pitch)
                plan[i] = (left, fn, group, motor, self.axis(group, motor))

    def compact_sections(self, fn, group, motor):
        """Avoid forcing unrelated branches below a deep incoming rail on A4."""
        if motor or self.f.height >= 250 or not any(lane.series for lane in group):
            return
        incoming, others = [], []
        for lane in group:
            feed = self.feeders.get(lane.top)
            on_sheet = feed and feed.wires[0].function == fn
            (incoming if on_sheet else others).append(lane)
        if not incoming or not others:
            return

        def devices(lanes):
            return {
                self.device(pin).id
                for lane in lanes
                for w in lane.wires
                for pin in (w.a, w.b)
            }

        # Keep PE and phase poles of a device together.
        if devices(incoming).isdisjoint(devices(others)):
            yield incoming
            yield others

    def run(self):
        f = self.f
        groups = []
        for fn, group, motor in self.sets():
            sections = list(self.compact_sections(fn, group, motor))
            if sections and all(
                max(self.axis(part, None)) + 110 <= f.width - 36 for part in sections
            ):
                for part in sections:
                    groups.append((fn, part, None, self.axis(part, None), f.width - 36))
                continue
            axes = self.axis(group, motor)
            margin = (
                84
                if any(
                    lane.branches
                    or any(
                        getattr(o, "kind", None) == "coil" for o, _, _ in lane.series
                    )
                    for lane in group
                )
                else 31
            )
            span = max(axes) + margin + (21 if len(group) == 2 and not motor else 26)
            demand = max(
                span, min(text_width(f.functions[fn].title, 2.5) + 26, f.width - 36)
            )
            if demand > f.width - 36:
                if motor or len(group) < 2:
                    raise ValueError(f"FLOW_HORIZONTAL_SPACE {fn}")
                count = next(
                    (i for i, dx in enumerate(axes) if dx + margin + 26 > f.width - 36),
                    len(group),
                )
                for i in range(0, len(group), max(1, count)):
                    part = group[i : i + count]
                    groups.append((fn, part, None, self.axis(part, None), f.width - 36))
            else:
                groups.append((fn, group, motor, axes, demand))
        remaining = 0
        pg = None
        previous = None
        plans = []
        sources, sinks = set(), set()
        for fn, group, motor, axes, demand in groups:
            func = f.functions[fn]
            roles = {f.ports[lane.top].role for lane in group}
            category = (
                "network"
                if roles == {"data"}
                else "controls"
                if not motor
                and not roles.intersection({"line", "pe"})
                and any(
                    pin in self.channels
                    for lane in group
                    for pin in (lane.top, lane.bottom)
                )
                or (
                    not motor
                    and any(
                        getattr(o, "kind", None) == "coil"
                        for lane in group
                        for o, a, b in lane.series
                    )
                )
                else func.family
            )
            top = {lane.top for lane in group}
            bottom = {lane.bottom for lane in group}
            needs_left = f.height < 250 and (
                any(len(lane.series) >= 5 for lane in group)
                or bool(top & sources & self.feeders.keys())
            )
            # A source that changes sides continues on the next sheet.
            if (
                pg is None
                or remaining < demand
                or previous != category
                or needs_left
                or top & sinks
                or bottom & sources
            ):
                remaining = f.width - 36
                pg = Page(
                    len(f.pages) + 1,
                    func.family,
                    func.title,
                    f.width,
                    f.height,
                    composed=True,
                )
                f.pages.append(pg)
                plans.append([])
                sources, sinks = set(), set()
            elif func.family != pg.family:
                pg.family = category
            previous = category
            sources.update(top)
            sinks.update(bottom)
            plans[-1].append((f.width - remaining + 8, fn, group, motor, axes))
            remaining -= demand
        self.space_continuations(plans)
        for pg, plan in zip(f.pages, plans, strict=True):
            f.plan_rails([(group, motor, left) for left, _, group, motor, _ in plan])
            heads = self.incoming(pg, plan)
            self.high, self.low = [], []
            for key, level in f.rail_levels.items():
                if level > f.height / 2:
                    y = min(
                        (pt[1] - 6 for pt in heads.values()), default=f.height - 32
                    ) - 5 * len(self.high)
                    self.high.append(y)
                else:
                    y = 65 + 5 * len(self.low)
                    self.low.append(y)
                f.rail_levels[key] = y
            for item in plan:
                self.draw(pg, *item)
            f.draw_rails(pg, heads=heads)
        if self.hosted != self.feeders.keys():
            raise ValueError("FLOW_DISTRIBUTION_MISSING_HOST")
