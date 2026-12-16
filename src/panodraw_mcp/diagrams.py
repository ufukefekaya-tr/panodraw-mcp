"""Source-bound schematic compositions. Layout consumes connections from the project."""

from collections import defaultdict
from itertools import pairwise

from .controls import draw_controls, text
from .model import (
    DistributionDiagram,
    DriveDiagram,
    FieldDiagram,
    HeatingDiagram,
    PairDiagram,
    RelayDiagram,
    index,
    required,
)
from .scene import (
    Label,
    Page,
    Stroke,
    draw_device_path,
    layout_strokes,
    stroke_hits_box,
)
from .symbols import Arc, Circle, Line, Polyline, Shape, Symbols, across, align_device
from .typography import text_width, wrap


class Composition:
    def __init__(self, project, paper, occurrences):
        self.project = project
        self.width, self.height = paper
        self.occurrences = occurrences
        self.symbols = Symbols(project)
        self.tables = {
            table: index(project, table)
            for table in (
                "devices",
                "ports",
                "device_paths",
                "terminals",
                "strips",
                "potentials",
                "nets",
                "cables",
                "cores",
                "channels",
            )
        }
        self.by_ends = defaultdict(list)
        for wire in project.wires:
            self.by_ends[frozenset((wire.a, wire.b))].append(wire)
        self.used = set()
        self.reference_tags = {}
        self.reference_slots = {}
        self.control_channels = set()
        self.control_symbols = set()
        self.terminal_by_port = {
            port: t for t in project.terminals for port in (t.inner, t.outer)
        }

    def get(self, table, key):
        return required(self.tables[table], key, self.page.family)

    def has_wire(self, a, b):
        return frozenset((a, b)) in self.by_ends

    def assert_open(self, port):
        if any(port in ends for ends in self.by_ends):
            raise ValueError(f"DIAGRAM_OPEN_PIN_IS_WIRED {port}")

    def owner(self, *pins, kind=None):
        devices = {self.get("ports", pin).device for pin in pins if pin is not None}
        if len(devices) != 1:
            raise ValueError(f"DIAGRAM_PORT_OWNERSHIP {self.page.family}")
        owner = self.get("devices", devices.pop())
        if kind and owner.kind not in kind:
            raise ValueError(f"DIAGRAM_DEVICE_KIND {owner.id}")
        return owner

    def point(self, xy):
        return round(xy[0] * self.width / 420, 2), round(xy[1] * self.height / 297, 2)

    def lines(self, *points, kind="symbol", identity="", start="", end=""):
        for a, b in pairwise(map(self.point, points)):
            if a != b:
                self.page.strokes.append(Stroke(a, b, kind, identity, start, end))

    def label(self, xy, text, width=80, size=2.5):
        x, y = self.point(xy)
        available = width * self.width / 420
        for i, line in enumerate(wrap(text, size, available)):
            self.page.labels.append(
                Label(x, y - i * (size + 1.5), line, size, available)
            )

    def port(self, port_id, xy, label=None, mark=True, show_owner=False):
        port = self.get("ports", port_id)
        if port_id in self.anchors:
            raise ValueError(f"DIAGRAM_PORT_PLACED_TWICE {port_id}")
        self.anchors[port_id] = xy
        position = self.point(xy)
        if mark:
            self.page.marks.append(position)
        self.occurrences[port_id].append((self.page.ordinal, *position))
        if label is not None:
            terminal = self.terminal_by_port.get(port_id)
            text = port.physical_pin or port.label
            if terminal:
                side = "IN" if terminal.inner == port_id else "OUT"
                text = f"{self.get('strips', terminal.strip).tag}:{terminal.position} {side}"
            elif show_owner:
                text = f"{self.get('devices', port.device).tag} {text}"
            self.label(label, text, width=43)

    def reserve_references(self, port, *positions):
        """Reserve visible, row-bound slots before resolving page numbers."""
        key = self.page.ordinal, *self.point(self.anchors[port])
        self.reference_slots[key] = tuple(self.point(xy) for xy in positions)

    def device_caption(self, xy, device, role, width):
        text = f"{device.tag}  {role}"
        self.label(xy, text, width, size=3.2)
        detail = device.model or device.description
        if detail:
            self.label((xy[0], xy[1] - 6.5), detail, width)

    def terminal(self, key, x, y, outer_first=False, caption=True):
        t = self.get("terminals", key)
        a, b = (t.outer, t.inner) if outer_first else (t.inner, t.outer)
        self.port(a, (x - 3, y), mark=False)
        self.port(b, (x + 3, y), mark=False)
        self.lines(
            (x - 3, y), (x + 3, y), kind="terminal", identity=key, start=a, end=b
        )
        self.circle(t, "terminal", x, y, 1.25)
        if caption:
            self.label(
                (x - 10, y - 7), f"{self.get('strips', t.strip).tag}:{t.position}", 30
            )
        self.terminals.add(key)
        return a, b

    def path(self, key, kind):
        path = self.get("device_paths", key)
        if path.kind not in kind:
            raise ValueError(f"DIAGRAM_FUNCTION_KIND {path.id}")
        return path

    def wire(self, a, b, *route, caption=None, width=62, stacked=False):
        candidates = self.by_ends[frozenset((a, b))]
        if len(candidates) != 1 or candidates[0].medium != "conductor":
            raise ValueError(f"DIAGRAM_NEEDS_UNIQUE_CONDUCTOR {a} {b}")
        w = candidates[0]
        if w.id in self.used:
            raise ValueError(f"DIAGRAM_WIRE_REUSED {w.id}")
        self.used.add(w.id)
        points = (self.anchors[a], *route, self.anchors[b])
        if any(x1 != x2 and y1 != y2 for (x1, y1), (x2, y2) in pairwise(points)):
            raise ValueError(f"DIAGRAM_WIRE_NEEDS_ORTHOGONAL_ROUTE {w.id}")
        self.lines(*points, kind="wire", identity=w.id, start=a, end=b)
        net = self.get("nets", w.net)
        potential = self.get("potentials", net.potential)
        tag = net.label or potential.label
        fields = [w.number, tag]
        if w.cable:
            label = self.get("cables", w.cable).tag
            if w.core:
                label += "/" + self.get("cores", w.core).label
            if stacked:
                self.label((caption[0], caption[1] - 7), label, width)
            else:
                fields.append(label)
        if caption is None:
            (x1, y), (x2, _) = points[:2]
            caption = (min(x1, x2) + 2, y + 3)
        self.label(caption, "  ".join(field for field in fields if field), width)

    def shape(self, device, role, *points):
        # Symbol geometry is deliberately kept out of the conductor layers.
        self.lines(*points, identity=device.id, start=role)

    def contact(self, path, x1, x2, y, *, a=None, include_operator=True):
        if a is None:
            a = path.a
        b = path.b if a == path.a else path.a
        self.port(a, (x1, y), mark=False)
        self.port(b, (x2, y), mark=False)
        first, second = map(self.point, ((x1, y), (x2, y)))
        if a != path.a:
            first, second = second, first
        draw_device_path(
            self.page,
            self.symbols.path(path),
            first,
            second,
            path.id,
            path.kind,
            include_operator=include_operator,
        )
        self.paths.add(path.id)
        return a, b

    def box(self, device, role, x1, y1, x2, y2):
        origin = self.point(((x1 + x2) / 2, (y1 + y2) / 2))
        points = tuple(
            (u - origin[0], v - origin[1])
            for u, v in map(self.point, ((x1, y1), (x2, y1), (x2, y2), (x1, y2)))
        )
        self.page.shapes.append(
            Shape(
                origin,
                (Polyline(points=points, closed=True),),
                identity=device.id,
                role=role,
            )
        )

    def circle(self, device, role, x, y, radius):
        self.page.shapes.append(
            Shape(
                self.point((x, y)),
                (Circle(center=(0, 0), radius=radius),),
                scale=self.width / 420,
                identity=device.id,
                role=role,
            )
        )

    def winding(self, device, role, x, top, bottom, sign):
        height = (top - bottom) / 4
        for k in range(4):
            self.page.shapes.append(
                Shape(
                    self.point((x, top - height * (k + 0.5))),
                    (
                        Arc(
                            center=(0, 0),
                            radius=height / 2,
                            start=270 if sign > 0 else 90,
                            sweep=180,
                        ),
                    ),
                    scale=self.width / 420,
                    identity=device.id,
                    role=role,
                )
            )

    def technical_symbol(self, key, device, role, x, y, *, scale=1, rotation=0):
        self.page.shapes.append(
            self.symbols.definitions[key].placed(
                *self.point((x, y)),
                rotation=rotation,
                scale=scale * self.width / 420,
                identity=device.id,
                role=role,
            )
        )

    def device_selection(self, device, role):
        binding = self.symbols.bindings.get(("device", device.id))
        if binding is None:
            return False
        try:
            positions = {
                pin: self.point(self.anchors[port])
                for pin, port in binding.ports.items()
            }
        except KeyError:
            raise ValueError(f"SYMBOL_DEVICE_LAYOUT_MISSING_PORT {device.id}") from None
        self.page.shapes.append(
            align_device(
                self.symbols.definitions[binding.symbol], positions, device.id, role
            )
        )
        return True

    def mechanical(self, device, role, a, b):
        origin, end = map(self.point, (a, b))
        self.page.shapes.append(
            Shape(
                origin,
                (
                    Line(
                        a=(0, 0),
                        b=(end[0] - origin[0], end[1] - origin[1]),
                        pen="mechanical",
                    ),
                ),
                identity=device.id,
                role=role,
            )
        )

    def open_port(self, port, xy, label):
        self.assert_open(port)
        self.port(port, xy, label=label)

    def drive(self, diagram):
        phases = diagram.phases
        earth = diagram.earth
        drive = self.owner(
            *(p.drive_input for p in phases),
            *(p.drive_output for p in phases),
            earth.drive_port,
            kind={"drive"},
        )
        motor = self.owner(
            *(p.motor_port for p in phases), earth.motor_port, kind={"motor"}
        )
        count = len(phases[0].poles)
        if not count or any(len(p.poles) != count for p in phases):
            raise ValueError(f"DIAGRAM_UNEQUAL_POLE_GROUPS {diagram.id}")
        pole_x = [92 + i * 140 / count for i in range(count)]
        shared_operators = set()
        for step, x in enumerate(pole_x):
            poles = [
                self.path(p.poles[step], {"breaker", "normally_open"}) for p in phases
            ]
            group = self.owner(*(port for p in poles for port in (p.a, p.b)))
            symbols = [self.symbols.path(p) for p in poles]
            uncertain = any(symbol.id == "protection-unresolved" for symbol in symbols)
            self.device_caption(
                (x - 3, 238), group, "3P ?" if uncertain else "3P", 132 / count
            )
            symbol = symbols[0]
            if symbol.shared_operator and all(
                other.id == symbol.id for other in symbols
            ):
                self.mechanical(
                    group, "mechanical_coupling", (x + 6, 172), (x + 6, 212)
                )
                if symbol.operator:
                    self.page.shapes.append(
                        Shape(
                            self.point((x + 6, 212)),
                            symbol.operator,
                            symbol=symbol.id,
                            identity=group.id,
                            role="group_operator",
                        )
                    )
                    shared_operators.update(path.id for path in poles)

        self.box(drive, "drive", 237, 152, 289, 231)
        self.shape(drive, "converter", (254, 179), (269, 218))
        self.label((245, 219), "3~", 25)
        self.label((270, 182), "3~", 25)
        tr = self.project.profile.language == "tr"
        role = "Sürücü" if tr else "Drive"
        self.label((245, 225), f"{drive.tag}  {role}", 43, size=3.2)
        if drive.model or drive.description:
            self.label((242, 158), drive.model or drive.description, 43)
        motor_radius = 10
        self.circle(motor, "motor", 372, 191, motor_radius)
        self.label((368, 193), "M", 18, size=4)
        self.label((367, 184), "3~", 18)
        self.device_caption((350, 225), motor, "Motor 3~", 60)

        for i, (phase, y) in enumerate(zip(phases, (212, 191, 170), strict=True)):
            self.port(phase.source_port, (30, y), (20, y + 7))
            inlet_a, previous = self.terminal(
                phase.inlet_terminal, 60, y, outer_first=True
            )
            self.wire(phase.source_port, inlet_a, width=29)
            for key, x in zip(phase.poles, pole_x, strict=True):
                path = self.path(key, {"breaker", "normally_open"})
                first = (
                    path.a if frozenset((previous, path.a)) in self.by_ends else path.b
                )
                a, b = self.contact(
                    path,
                    x,
                    x + 12,
                    y,
                    a=first,
                    include_operator=key not in shared_operators,
                )
                self.wire(previous, a, width=max(25, 130 / count - 13))
                previous = b
            self.port(phase.drive_input, (237, y), (243, y - 5))
            self.wire(previous, phase.drive_input, width=42)
            self.port(phase.drive_output, (289, y), (273, y - 5))
            inlet, outlet = self.terminal(phase.field_terminal, 321, y)
            self.port(phase.motor_port, (350, y), (333, y - 5))
            self.wire(phase.drive_output, inlet, width=33)
            self.wire(outlet, phase.motor_port, width=36)
            dy = (1 - i) * 5
            self.shape(
                motor,
                "phase_lead",
                (350, y),
                (352 + 2 * i, y),
                (352 + 2 * i, 191 + dy),
                (372 - (motor_radius**2 - dy**2) ** 0.5, 191 + dy),
            )

        self.port(earth.source_port, (30, 121), (18, 129))
        inlet, outlet = self.terminal(earth.inlet_terminal, 60, 121, outer_first=True)
        self.port(earth.bond, (111, 121), (98, 103))
        self.port(earth.drive_port, (256, 152), (262, 154))
        self.port(earth.motor_port, (372, 149), (378, 149))
        self.shape(motor, "frame_pe", (372, 149), (372, 191 - motor_radius))
        field_a, field_b = self.terminal(earth.field_terminal, 321, 94)
        self.wire(earth.source_port, inlet, width=30)
        self.wire(outlet, earth.bond)
        self.wire(earth.bond, earth.drive_port, (256, 121), caption=(188, 125))
        self.wire(earth.bond, field_a, (111, 94), caption=(207, 98))
        self.wire(field_b, earth.motor_port, (372, 94), caption=(329, 99), width=52)

        aux = [
            pin
            for pin in self.project.ports
            if pin.device == drive.id
            and pin.id not in self.anchors
            and any(pin.id in ends for ends in self.by_ends)
        ]
        claims = [
            pin
            for pin in getattr(getattr(self.project, "imported", None), "pins", ())
            if pin.device == drive.id and pin.open and pin.port is None
        ]
        for i, pin in enumerate(sorted(aux, key=lambda item: item.id)):
            x = 241 + (i + 0.5) * 44 / len(aux)
            self.port(pin.id, (x, 236))
            tag = pin.physical_pin or pin.label
            self.reference_tags[(self.page.ordinal, *self.point((x, 236)))] = tag
            self.shape(drive, "aux_port", (x, 231), (x, 236))
            self.label((x - 4, 241), tag, width=22)
        self.open_pin_notes(drive, claims, x=289, bottom=152, top=231)

    def open_pin_notes(self, device, claims, *, x, bottom, top):
        candidates = iter(range(bottom + 5, top - 2, 7))
        for pin in sorted(claims, key=lambda item: (item.pin, item.source_port)):
            status = text(self, "açık uç", "open terminal")
            caption = f"{device.tag} {pin.pin} {status}"
            for y in candidates:
                a, b = self.point((x + 1, y - 2)), self.point((x + 10, y + 3))
                box = a[0], a[1], b[0] + text_width(caption, 2.5), b[1]
                if any(
                    stroke_hits_box(stroke, box) for stroke in layout_strokes(self.page)
                ):
                    continue
                if any(
                    label.x < box[2]
                    and label.x + text_width(label.text, label.size) > box[0]
                    and label.y - 0.85 < box[3]
                    and label.y + label.size > box[1]
                    for label in self.page.labels
                ):
                    continue
                self.shape(device, "source_declared_open_stub", (x, y), (x + 7, y))
                self.circle(device, "source_declared_open_pin", x + 7, y, 0.75)
                self.label((x + 10, y - 1), caption, width=62)
                break
            else:
                raise ValueError(f"OPEN_TERMINALS_NEED_DRAWING_SPACE {device.id}")

    def ground(self, device, x, y):
        self.technical_symbol("earth", device, "protective_earth", x, y, scale=1.6)

    def heating(self, d):
        breaker = self.path(d.breaker, {"breaker"})
        contact = self.path(d.contact, {"normally_open", "normally_closed"})
        coil = self.path(d.coil, {"coil"})
        relay = self.owner(
            contact.a,
            contact.b,
            d.open_contact,
            coil.a,
            coil.b,
            kind={"relay", "contactor"},
        )
        trafo = self.owner(*d.primary, *d.secondary, d.unused_secondary_end, d.earth)
        load = self.owner(*d.load, kind={"load", "custom"})
        self.port(d.line, (31, 211), (19, 220))
        self.port(d.neutral, (31, 150), (19, 159))
        qf_a, qf_b = self.contact(breaker, 81, 95, 211)
        line_port = qf_b
        relay_a = (
            contact.a
            if frozenset((line_port, contact.a)) in self.by_ends
            else contact.b
        )
        relay_b = contact.b if relay_a == contact.a else contact.a
        if d.open_contact:
            if contact.kind != "normally_open":
                raise ValueError("OPEN_ALTERNATE_CONTACT_REQUIRES_NO_PATH")
            self.port(relay_a, (140, 211))
            self.port(relay_b, (155, 211))
            self.open_port(d.open_contact, (155, 195), (159, 193))
            self.shape(relay, "changeover_arm", (140, 211), (155, 195))
            self.paths.add(contact.id)
        else:
            self.contact(contact, 140, 155, 211, a=relay_a)
        self.device_caption((76, 231), self.owner(breaker.a, breaker.b), "", 64)
        self.label(
            (133, 231),
            f"{relay.tag}  {'Röle' if self.project.profile.language == 'tr' else 'Relay'}  "
            f"{'1CO' if d.open_contact else 'NO' if contact.kind == 'normally_open' else 'NC'}",
            65,
            size=3.2,
        )
        for pin, x in ((relay_a, 133), (relay_b, 154)):
            self.label((x, 202), self.get("ports", pin).label, 20)
        self.wire(d.line, qf_a)
        self.wire(qf_b, relay_a)
        for pair, x in ((d.primary, 220), (d.secondary, 248)):
            upper_label = (x + 13, 205) if x == 248 else (x + 2, 221)
            self.port(pair[0], (x, 211), upper_label)
            self.port(pair[1], (x, 150), (x + 2, 139))
        self.device_caption((219, 248), trafo, "", 80)
        self.winding(trafo, "primary_winding", 220, 211, 150, -1)
        self.winding(trafo, "secondary_winding", 248, 211, 150, 1)
        self.shape(trafo, "magnetic_core", (232, 157), (232, 205))
        self.shape(trafo, "magnetic_core", (236, 157), (236, 205))
        if d.unused_secondary_end:
            self.open_port(d.unused_secondary_end, (278, 233), (281, 232))
            self.winding(trafo, "secondary_extension", 248, 233, 211, 1)
            self.shape(trafo, "unused_secondary_end", (248, 233), (278, 233))
        self.wire(relay_b, d.primary[0])
        self.wire(d.neutral, d.primary[1], caption=(73, 154))

        for i, y in enumerate((211, 150)):
            inside, outside = self.terminal(d.field_terminals[i], 307, y)
            self.port(d.load[i], (368, y))
            self.wire(d.secondary[i], inside, caption=(263, y + 4))
            self.wire(outside, d.load[i], caption=(319, y + 4), width=60)
        self.page.shapes.append(
            across(
                self.symbols.definitions["heater"],
                self.point((368, 211)),
                self.point((368, 150)),
                load.id,
                "heating_element",
            )
        )
        self.device_caption((337, 239), load, "", 72)

        self.port(d.earth_source, (32, 112), (21, 119))
        self.port(d.earth, (234, 112), (240, 113))
        self.shape(trafo, "frame_pe", (234, 106), (234, 128))
        for x in range(209, 263, 5):
            self.shape(trafo, "frame_pe", (x, 128), (x + 3, 128))
        self.ground(trafo, 234, 106)
        self.wire(d.earth_source, d.earth, caption=(93, 116))

        self.port(d.coil_supply, (32, 66), (20, 74), show_owner=True)
        self.port(d.coil_return, (349, 66), (334, 74), show_owner=True)
        self.control_channels.update(
            row.id for row in self.project.channels if row.port == d.coil_return
        )
        self.control_symbols.add(load.id)
        coil_a = (
            coil.a if frozenset((coil.a, d.coil_supply)) in self.by_ends else coil.b
        )
        a, b = self.contact(coil, 141, 155, 66, a=coil_a)
        self.label((132, 59), self.get("ports", a).label, 19)
        self.label((154, 59), self.get("ports", b).label, 19)
        self.label(
            (133, 52),
            f"{relay.tag}  {'Bobin' if self.project.profile.language == 'tr' else 'Coil'}",
            55,
            size=3.2,
        )
        self.wire(d.coil_supply, a)
        self.wire(b, d.coil_return)
        self.relations.append((self.point((147, 211)), self.point((148, 66)), "R"))

    def sheet_groups(self):
        """Pack related functions only. Circuit order within a source is significant."""
        order = (
            "drive_power",
            "device_pair",
            "transformer_heating",
            "dc_supply",
            "terminal_distribution",
            "dc_consumers",
            "field_inputs",
            "relay_outputs",
        )
        pending = []
        space = 0
        previous = None
        last_owners = set()
        for diagram in sorted(
            self.project.diagrams, key=lambda d: (order.index(d.kind), d.id)
        ):
            if isinstance(diagram, (FieldDiagram, RelayDiagram)):
                capacity = int((self.width - 32) // 96)
                for branch in diagram.circuits:
                    ch = required(self.tables["channels"], branch.channel, diagram.id)
                    device = required(self.tables["ports"], ch.port, diagram.id).device
                    key = (diagram.kind, device, ch.direction)
                    if pending and (key != previous or not space):
                        yield pending
                        pending = []
                    if not pending:
                        space = capacity
                    pending.append((diagram, branch))
                    previous = key
                    space -= 1
                continue
            weight, capacity = 1, 1
            key = diagram.kind
            if isinstance(diagram, PairDiagram):
                capacity = 2
                owners = {
                    required(self.tables["ports"], port, diagram.id).device
                    for port in (*diagram.left_ports, *diagram.right_ports)
                }
                if pending and key == previous and not owners.intersection(last_owners):
                    space = 0
                last_owners = owners
            if isinstance(diagram, DistributionDiagram):
                weight, capacity = len(diagram.chains), 4
                key = (
                    diagram.kind,
                    frozenset(
                        required(self.tables["terminals"], t, diagram.id).strip
                        for row in diagram.chains
                        for t in row
                    ),
                )
            if pending and (key != previous or weight > space):
                yield pending
                pending = []
            if not pending:
                space = capacity
            pending.append((diagram, None))
            previous = key
            space -= weight
        if pending:
            yield pending

    def draw(self, group, ordinal):
        diagram = group[0][0]
        family, title = diagram.id, diagram.title
        if group[0][1] is not None:
            channels = [self.tables["channels"][branch.channel] for _, branch in group]
            plc = self.tables["devices"][self.tables["ports"][channels[0].port].device]
            addresses = [
                ch.address or self.tables["ports"][ch.port].label for ch in channels
            ]
            if len(set(d.id for d, _ in group)) > 1 or len(group) != len(
                diagram.circuits
            ):
                family = f"{channels[0].direction}-{channels[0].id}"
                role = (
                    text(self, "Saha girişleri", "Field inputs")
                    if isinstance(diagram, FieldDiagram)
                    else text(self, "Röle çıkışları", "Relay outputs")
                )
                title = f"{plc.tag}  /  {role}  /  {addresses[0]} – {addresses[-1]}"
        elif len(group) > 1:
            family = " + ".join(d.id for d, _ in group)
            title = "  /  ".join(d.title for d, _ in group)
            if isinstance(diagram, DistributionDiagram):
                strips = sorted(
                    {
                        self.tables["strips"][self.tables["terminals"][key].strip].tag
                        for item, _ in group
                        for chain in item.chains
                        for key in chain
                    }
                )
                title = (
                    ", ".join(strips)
                    + "  /  "
                    + text(
                        self,
                        "Dağıtım ve klemens köprüleri",
                        "Distribution and terminal bridges",
                    )
                )
        self.page = Page(ordinal, family, title, self.width, self.height)
        self.page.composed = True
        self.anchors, self.paths, self.terminals, self.relations = {}, set(), set(), []
        if isinstance(diagram, DriveDiagram):
            self.drive(diagram)
        elif isinstance(diagram, HeatingDiagram):
            self.heating(diagram)
        else:
            draw_controls(self, group)
        return self.page, self.paths | self.terminals, self.relations
