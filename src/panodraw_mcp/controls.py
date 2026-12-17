"""Functional control, field and distribution drawings over canonical port identities."""

from itertools import pairwise

from .model import (
    DCConsumers,
    DistributionDiagram,
    FieldDiagram,
    PairDiagram,
    RelayDiagram,
    SupplyDiagram,
)
from .symbols import across


def text(c, tr, en):
    return tr if c.project.profile.language == "tr" else en


def mark_function(c, left, right, role):
    c.relations.append((c.point(left), c.point(right), role))


def component(c, symbol, d, role, a, b, *, path=None):
    c.page.shapes.append(across(symbol, c.point(a), c.point(b), path or d.id, role))


def potential_label(c, a, b):
    (wire,) = c.by_ends[frozenset((a, b))]
    net = c.get("nets", wire.net)
    potential = c.get("potentials", net.potential)
    if potential.voltage_v is None:
        return potential.label
    polarity = "+" if potential.role == "positive" and potential.voltage_v else ""
    current = f" {potential.current_type.upper()}" if potential.current_type else ""
    return f"{polarity}{potential.voltage_v:g} V{current}"


def vertical_terminal(c, key, x, y):
    terminal = c.get("terminals", key)
    a, b = terminal.inner, terminal.outer
    c.port(a, (x, y + 2.5), mark=False)
    c.port(b, (x, y - 2.5), mark=False)
    c.lines((x, y + 2.5), (x, y - 2.5), kind="terminal", identity=key, start=a, end=b)
    c.terminals.add(key)
    c.circle(terminal, "terminal", x, y, 1.25)
    c.label(
        (x + 2.5, y - 1),
        f"{c.get('strips', terminal.strip).tag}:{terminal.position}",
        23,
    )
    return a, b


def lead(c, a, b, x, y, width=23):
    c.wire(a, b, caption=(x + 2.5, y), width=width, stacked=True)


def plc_bank(c, group):
    branches = [item[1] for item in group]
    channels = [c.get("channels", b.channel) for b in branches]
    plc = c.owner(*(ch.port for ch in channels), kind={"plc"})
    outputs = isinstance(group[0][0], RelayDiagram)
    role = "plc_do" if outputs else "plc_input"
    step = 384 / len(branches)
    common_points = set()
    c.box(plc, role, 18, 222, 402, 251)
    c.shape(plc, role, (18, 241), (402, 241))
    c.label(
        (22, 244),
        f"{plc.tag}    {plc.model or plc.description or ''}    /    {channels[0].direction}",
        350,
        size=3.25,
    )
    previous_contact = None
    for i, (branch, channel) in enumerate(zip(branches, channels, strict=True)):
        if i:
            cut = 18 + i * step
            c.shape(plc, role, (cut, 222), (cut, 241))
        c.anchors = {}
        c.control_channels.add(channel.id)
        x = 18 + (i + 0.5) * step - 48
        pin = x + (16 if outputs else 68)
        address = channel.address or c.get("ports", channel.port).label
        c.port(channel.port, (pin, 222))
        c.label((x + 5, 233), address, 55, size=3.5)
        c.label((x + 5, 226), channel.name, 84, size=2.8)
        if outputs:
            if branch.common and branch.common not in common_points:
                c.owner(channel.port, branch.common, kind={"plc"})
                c.port(branch.common, (x + 81, 251))
                c.label((x + 75, 244), c.get("ports", branch.common).label, 18)
                common_points.add(branch.common)
            previous_contact = relay(c, branch, channel, x, previous_contact)
        else:
            field(c, branch, channel, x)


def relay(c, r, channel, x, previous):
    coil = c.path(r.coil, {"coil"})
    contact = c.path(r.contact, {"normally_open"})
    d = c.owner(
        coil.a,
        coil.b,
        contact.a,
        contact.b,
        r.unused_contact,
        kind={"relay", "contactor"},
    )
    if channel.direction != "DO":
        raise ValueError(f"DIAGRAM_NEEDS_DO {channel.id}")
    coil_in = coil.a if c.has_wire(r.feed, coil.a) else coil.b
    coil_out = coil.b if coil_in == coil.a else coil.a
    common = contact.a if c.has_wire(coil_in, contact.a) else contact.b
    switched = contact.b if common == contact.a else contact.a
    a, b, ret = x + 16, x + 46, x + 72

    c.port(coil_out, (a, 193))
    c.port(coil_in, (a, 171))
    c.paths.add(coil.id)
    top, bottom = (a, 193), (a, 171)
    if coil_out != coil.a:
        top, bottom = bottom, top
    component(c, c.symbols.path(coil), d, "coil", top, bottom, path=coil.id)
    c.label((a + 8, 181), d.tag, 19, size=3)
    c.label((a + 3, 191), c.get("ports", coil_out).label, 13)
    c.label((a + 3, 173), c.get("ports", coil_in).label, 13)
    lead(c, channel.port, coil_out, a, 207)
    if previous and previous[0] == r.feed:
        # Continue the actual physical jumper, without duplicating its source port.
        c.anchors[r.feed] = previous[1]
        c.wire(
            r.feed,
            coil_in,
            (previous[1][0], 165),
            (x + 2, 165),
            (x + 2, 171),
            caption=(x - 23, 168),
            width=23,
        )
    else:
        c.port(r.feed, (b, 205), (b + 3, 209), show_owner=True)
        c.wire(r.feed, coil_in, (b, 171), caption=(b + 3, 191), width=30)

    c.port(common, (b, 151))
    c.port(switched, (b, 132))
    c.paths.add(contact.id)
    c.wire(coil_in, common, (a, 151), caption=(a + 2, 154.5), width=25)
    c.label((b - 9, 153), c.get("ports", common).label, 9)
    c.label((b + 3, 132), c.get("ports", switched).label, 9)
    if r.unused_contact:
        c.open_port(r.unused_contact, (b - 10, 132), (b - 17, 131))
        c.shape(d, "changeover_arm", (b, 151), (b - 10, 132))
    else:
        top, bottom = (b, 151), (b, 132)
        if common != contact.a:
            top, bottom = bottom, top
        component(
            c, c.symbols.path(contact), d, "normally_open", top, bottom, path=contact.id
        )
    c.label((b - 29, 141), d.tag, 18, size=3)
    mark_function(c, (a, 182), (b, 142), "R")

    inner, outer = vertical_terminal(c, r.outlet, b, 107)
    lead(c, switched, inner, b, 122)
    if r.load_kind is None:
        c.assert_open(outer)
        c.label((b - 20, 92), text(c, "Saha ucu açık", "Field terminal open"), 47)
        return common, (b, 151)
    if not (r.load_ports and r.return_terminal and r.return_source):
        raise ValueError(f"DIAGRAM_LOAD_NEEDS_TWO_COMPLETE_PATHS {d.id}")
    load = c.owner(*r.load_ports, kind={"load"})
    c.control_symbols.add(load.id)
    load_in, load_out = r.load_ports
    c.port(r.return_source, (ret, 149), (ret - 7, 156), show_owner=True)
    rin, rout = vertical_terminal(c, r.return_terminal, ret, 107)
    lead(c, r.return_source, rin, ret, 129)
    c.port(load_in, (b, 71))
    c.port(load_out, (ret, 71))
    lead(c, outer, load_in, b, 93)
    lead(c, rout, load_out, ret, 93)
    if r.load_kind == "solenoid_valve":
        symbol = "solenoid-valve"
        role = text(c, "Valf bobini", "Solenoid valve")
    elif r.load_kind == "solenoid":
        symbol = "solenoid"
        role = text(c, "Selenoid", "Solenoid")
    else:
        symbol = "indicator"
        role = text(c, "İkaz lambası", "Indicator")
    component(c, c.symbols.definitions[symbol], load, symbol, (b, 71), (ret, 71))
    c.label((b - 5, 55), f"{load.tag}   {role}", 53, size=3.15)
    return common, (b, 151)


def field(c, branch, channel, x):
    if channel.direction not in {"DI", "AI"}:
        raise ValueError(f"DIAGRAM_NEEDS_INPUT {channel.id}")
    signal = x + 68
    inside, outside = vertical_terminal(c, branch.signal_terminal, signal, 154)
    lead(c, channel.port, inside, signal, 184)
    if branch.device_kind == "open":
        if branch.signal or branch.supply or branch.return_supply:
            raise ValueError("OPEN_INPUT_HAS_FIELD_DEVICE")
        c.assert_open(outside)
        c.label((signal - 31, 139), text(c, "Saha ucu açık", "Field terminal open"), 53)
        return
    if not branch.signal or not branch.supply:
        raise ValueError(f"FIELD_DIAGRAM_NEEDS_SIGNAL_AND_SUPPLY {channel.id}")
    pins = [branch.signal, branch.supply.port]
    if branch.return_supply:
        pins.append(branch.return_supply.port)
    sensor = branch.device_kind in {"pnp_no", "pulse_sensor", "sensor"}
    d = c.owner(*pins, kind={"sensor"} if sensor else {"switch"})
    c.control_symbols.add(d.id)
    if sensor != bool(branch.return_supply):
        raise ValueError(f"FIELD_DIAGRAM_SUPPLY_COUNT {d.id}")
    c.port(branch.signal, (signal, 105))
    lead(c, outside, branch.signal, signal, 133)
    supply_labels = {}
    for supply, pin in ((branch.supply, x + 10), (branch.return_supply, x + 39)):
        if supply is None:
            continue
        c.port(supply.feed, (pin, 203), (pin - 5, 209), show_owner=True)
        inner, outer = vertical_terminal(c, supply.terminal, pin, 154)
        lead(c, supply.feed, inner, pin, 180)
        c.port(supply.port, (pin, 105))
        lead(c, outer, supply.port, pin, 133)
        supply_labels[pin] = potential_label(c, outer, supply.port)
    c.box(d, "field_sensor" if sensor else "field_control", x + 3, 71, x + 79, 105)
    for pin, label_value in supply_labels.items():
        c.label((pin + (-4 if sensor else 2), 98), label_value, 25)
    c.label(
        (signal + (-4 if sensor else 1), 98),
        "OUT" if sensor else text(c, "Sinyal", "Signal"),
        16,
    )
    label = {
        "pnp_no": "PNP NO",
        "pulse_sensor": text(c, "Metraj darbesi", "Meter pulse"),
        "sensor": text(c, "Sensör", "Sensor"),
        "pushbutton": text(c, "Buton", "Pushbutton"),
        "stop_contact": text(c, "Acil stop izleme", "Emergency stop indication"),
    }[branch.device_kind]
    c.label((x + 6, 60), f"{d.tag}    {label}", 81, size=3.1)
    if branch.device_kind == "pnp_no":
        c.shape(d, "pnp_function", (x + 34, 94), (x + 34, 76))
        c.shape(d, "pnp_function", (x + 34, 90), (x + 46, 95))
        c.shape(d, "pnp_function", (x + 44, 96), (x + 39, 92.08), (x + 45, 91.3))
        c.shape(d, "pnp_function", (x + 34, 80), (x + 46, 75))
    elif branch.device_kind == "pulse_sensor":
        c.shape(
            d,
            "pulse_function",
            (x + 25, 78),
            (x + 31, 78),
            (x + 31, 92),
            (x + 44, 92),
            (x + 44, 78),
            (x + 51, 78),
        )
    elif not sensor:
        ends = {branch.supply.port, branch.signal}
        contacts = [
            path
            for path in c.tables["device_paths"].values()
            if {path.a, path.b} == ends
            and path.kind in {"normally_open", "normally_closed"}
        ]
        stop = branch.device_kind == "stop_contact"
        if contacts:
            (contact,) = contacts
            c.paths.add(contact.id)
            bound = c.symbols.bindings.get(("path", contact.id))
            state = "nc" if contact.kind == "normally_closed" else "no"
            normal = {
                (True, "nc"): "emergency-stop",
                (True, "no"): "emergency-no",
                (False, "nc"): "pushbutton-nc",
                (False, "no"): "pushbutton",
            }[stop, state]
            graphic = c.symbols.definitions[bound.symbol if bound else normal]
        else:
            graphic = c.symbols.definitions[
                "emergency-unresolved" if stop else "pushbutton-unresolved"
            ]
            c.label(
                (x + 6, 53),
                text(c, "Kontak tipi belirsiz", "Contact state unknown"),
                80,
            )
        c.shape(d, "control_lead", (x + 10, 105), (x + 10, 83), (x + 27, 83))
        c.shape(d, "control_lead", (signal, 105), (signal, 83), (x + 50, 83))
        first, second = (x + 27, 83), (x + 50, 83)
        if contacts and contacts[0].a != branch.supply.port:
            first, second = second, first
        component(
            c,
            graphic,
            d,
            "manual_control",
            first,
            second,
            path=contacts[0].id if contacts else None,
        )


def paired(c, diagram, top):
    left = c.owner(*diagram.left_ports, kind={"plc", "drive", "network", "custom"})
    right = c.owner(*diagram.right_ports, kind={"drive", "load", "network", "custom"})
    c.device_caption((31, top), left, "", 117)
    c.device_caption((314, top), right, "", 91)
    if diagram.rating:
        c.label((314, top - 12), diagram.rating, 91)
    if diagram.right_kind == "resistor":
        c.control_symbols.add(right.id)
    for i, y in enumerate((top - 35, top - 73)):
        a, b = diagram.left_ports[i], diagram.right_ports[i]
        c.port(a, (121, y), (86, y + 5))
        c.port(
            b,
            ((351 if diagram.right_kind == "resistor" else 306), y),
            (359 if diagram.right_kind == "resistor" else 314, y + 5),
        )
        if diagram.terminals:
            inner, outer = c.terminal(diagram.terminals[i], 235, y)
            c.wire(a, inner, caption=(148, y + 4))
            c.wire(outer, b, caption=(253, y + 4), width=74)
        else:
            c.wire(a, b, caption=(162, y + 4))
    if not c.device_selection(left, "paired_device"):
        c.box(left, "paired_device", 30, top - 90, 121, top - 19)
    if not c.device_selection(right, "paired_device"):
        if diagram.right_kind == "resistor":
            component(
                c,
                c.symbols.definitions["braking-resistor"],
                right,
                "braking_resistor",
                (351, top - 35),
                (351, top - 73),
            )
        else:
            c.box(right, "paired_device", 306, top - 90, 394, top - 19)


def distribution(c, diagram, top):
    for row, chain in enumerate(diagram.chains):
        if len(chain) < 2:
            raise ValueError(f"DIAGRAM_NEEDS_TERMINAL_CHAIN {diagram.id}")
        y = top - row * 47
        origin = 65 if diagram.crosslinks else 44
        spacing = (368 - origin) / (len(chain) - 1)
        if spacing < 22:
            raise ValueError(f"TERMINAL_CHAIN_EXCEEDS_SHEET {diagram.id}")
        for i, terminal in enumerate(chain):
            t = c.get("terminals", terminal)
            x = origin + i * spacing
            c.port(t.inner, (x, y))
            c.port(t.outer, (x, y - 15))
            c.lines(
                (x, y),
                (x, y - 15),
                kind="terminal",
                identity=t.id,
                start=t.inner,
                end=t.outer,
            )
            c.terminals.add(t.id)
            c.label(
                (x - 14, y - 22), f"{c.get('strips', t.strip).tag}:{t.position}", 34
            )
        for a, b in pairwise(chain):
            a, b = c.get("terminals", a).inner, c.get("terminals", b).inner
            c.wire(a, b, width=spacing - 3)
    for step, (a, b) in enumerate(diagram.crosslinks):
        a, b = c.get("terminals", a).inner, c.get("terminals", b).inner
        ax, ay = c.anchors[a]
        bx, by = c.anchors[b]
        lane = min(ax, bx) - 36 - step * 5
        c.wire(
            a,
            b,
            (lane, ay),
            (lane, by),
            caption=(lane + 2.5, (ay + by) / 2 - 6),
            width=29,
        )


def supply(c, d):
    device = c.owner(
        d.line, d.neutral, d.earth, d.positive, d.return_port, kind={"supply"}
    )
    path = c.path(d.breaker, {"breaker"})
    c.box(device, "ac_dc_supply", 191, 111, 282, 221)
    c.shape(device, "ac_dc_supply", (215, 127), (256, 194))
    c.device_caption((199, 245), device, "", 120)
    c.label((206, 179), "AC", 34, size=3)
    c.label((253, 152), "DC", 26, size=3)
    breaker = c.owner(path.a, path.b)
    a = path.a if c.has_wire(d.feed, path.a) else path.b
    a, b = c.contact(path, 97, 116, 196, a=a)
    c.device_caption((89, 218), breaker, "", 87)
    inputs = (
        (d.feed, d.line, d.line_upstream, 196),
        (d.neutral_feed, d.neutral, d.neutral_upstream, 160),
        (d.earth_feed, d.earth, None, 124),
    )
    for left, right, upstream, y in inputs:
        if upstream:
            terminal = c.terminal_by_port[left]
            source_side, load_side = c.terminal(
                terminal.id, 64, y, outer_first=left == terminal.inner
            )
            if load_side != left:
                raise ValueError("SUPPLY_TERMINAL_DIRECTION")
            c.port(upstream, (29, y), (20, y + 10), show_owner=True)
            c.wire(upstream, source_side, caption=(32, y + 3), width=28)
        else:
            c.port(left, (29, y), (20, y + 9), show_owner=True)
        c.port(right, (191, y), (197, y - 7))
        if right == d.line:
            c.wire(left, a, caption=(70 if upstream else 45, y + 4))
            c.wire(b, right, caption=(133, y + 4))
        else:
            c.wire(left, right, caption=(91 if upstream else 62, y + 4))
    for port, terminal, y in (
        (d.positive, d.positive_terminal, 196),
        (d.return_port, d.return_terminal, 145),
    ):
        c.port(port, (282, y), (245, y + 4))
        inner, outer = c.terminal(terminal, 348, y)
        c.reserve_references(inner, (305, y - 7), (305, y - 13))
        c.reserve_references(outer, (363, y - 7), (363, y - 13))
        c.wire(port, inner, caption=(302, y + 3), width=41)


def dc_consumers(c, diagram):
    for i, group in enumerate(diagram.groups):
        c.anchors = {}
        d = c.owner(*(row.port for row in group))
        y = 232 - i * 68
        if not 1 <= len(group) <= 5:
            raise ValueError(f"DC_DEVICE_PORT_GROUP_EXCEEDS_SHEET {d.id}")
        bottom = y - 22 - (len(group) - 1) * 8.5
        c.box(d, "dc_device", 280, bottom, 397, y + 3)
        c.shape(d, "dc_device", (280, y - 10), (397, y - 10))
        c.label((289, y - 6), d.tag, 34, size=3)
        description = d.model or d.description
        if description:
            c.label((321, y - 6), description, 73)
        for j, row in enumerate(group):
            pos = y - 15 - j * 8.5
            c.port(row.feed, (126, pos), (94, pos - 1), show_owner=True)
            c.reserve_references(row.feed, (21, pos - 1), (56, pos - 1))
            c.port(row.port, (280, pos), (290, pos - 1))
            c.reserve_references(row.port, (252, pos + 2), (222, pos + 2))
            if row.designation:
                c.label((332, pos - 1), row.designation, 61)
            c.wire(row.feed, row.port, caption=(153, pos + 2))


def draw_controls(c, group):
    diagram = group[0][0]
    if isinstance(diagram, (RelayDiagram, FieldDiagram)):
        plc_bank(c, group)
    elif isinstance(diagram, PairDiagram):
        for i, (item, _) in enumerate(group):
            c.anchors = {}
            paired(c, item, 244 - i * 101)
    elif isinstance(diagram, DistributionDiagram):
        row = 0
        for item, _ in group:
            c.anchors = {}
            distribution(c, item, 225 - row * 47)
            row += len(item.chains)
    elif isinstance(diagram, SupplyDiagram):
        supply(c, diagram)
    elif isinstance(diagram, DCConsumers):
        dc_consumers(c, diagram)
    else:
        raise ValueError(f"UNKNOWN_FUNCTIONAL_DIAGRAM {diagram.id}")
