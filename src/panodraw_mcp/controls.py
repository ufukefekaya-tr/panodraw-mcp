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


def text(c, tr, en):
    return tr if c.project.profile.language == "tr" else en


def owner_label(c, port_id):
    p = c.get("ports", port_id)
    return c.get("devices", p.device).tag


def mark_function(c, left, right, role):
    c.relations.append((c.point(left), c.point(right), role))


def coil_shape(c, d, top, bottom, x, role):
    c.box(d, role, x - 5, bottom + 6, x + 5, top - 6)
    c.shape(d, role, (x, top), (x, top - 6))
    c.shape(d, role, (x, bottom + 6), (x, bottom))


def relay(c, r, y):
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
    channel = c.get("channels", r.channel)
    c.control_channels.add(channel.id)
    if channel.direction != "DO":
        raise ValueError(f"DIAGRAM_NEEDS_DO {channel.id}")
    plc = c.owner(channel.port, r.common, kind={"plc"})
    coil_in = coil.a if c.has_wire(r.feed, coil.a) else coil.b
    coil_out = coil.b if coil_in == coil.a else coil.a
    common = contact.a if c.has_wire(coil_in, contact.a) else contact.b
    switched = contact.b if common == contact.a else contact.a
    switched_y = y - 34

    c.port(r.feed, (29, y), (20, y + 10), show_owner=True)
    a, b = c.contact(coil, 142, 158, y, a=coil_in)
    c.label(
        (112, y + 13),
        f"{d.tag}  {text(c, 'Arayüz rölesi / Bobin', 'Interface relay / Coil')}",
        90,
        size=3.0,
    )
    c.label((132, y - 8), c.get("ports", a).label, 22)
    c.label((156, y - 8), c.get("ports", b).label, 22)

    c.box(plc, "plc_do", 300, y - 19, 398, y + 14)
    c.port(channel.port, (300, y), mark=True)
    c.label(
        (308, y + 6),
        f"{plc.tag}  DO  {channel.address or c.get('ports', channel.port).label}",
        84,
        size=3.0,
    )
    c.label((308, y - 8), channel.name, 86)
    if r.common:
        c.port(r.common, (385, y - 19))
        c.label((366, y - 15), c.get("ports", r.common).label, 24)
    c.wire(r.feed, coil_in, caption=(49, y + 3))
    c.wire(coil_out, channel.port, caption=(181, y + 3))

    if r.unused_contact:
        c.port(common, (142, switched_y))
        c.port(switched, (158, switched_y))
        c.open_port(r.unused_contact, (158, switched_y - 12), (162, switched_y - 15))
        c.shape(d, "changeover_arm", (142, switched_y), (157.25, switched_y - 12))
        c.paths.add(contact.id)
    else:
        c.contact(contact, 142, 158, switched_y, a=common)
    c.label((106, switched_y + 8), d.tag, 31)
    c.label((132, switched_y - 8), c.get("ports", common).label, 19)
    c.label((155, switched_y + 5), c.get("ports", switched).label, 20)
    c.wire(coil_in, common, caption=(118, y - 19), width=23)
    mark_function(c, (150, y), (150, switched_y), "R")

    terminal_in, terminal_out = c.terminal(r.outlet, 264, switched_y)
    c.wire(switched, terminal_in, caption=(181, switched_y + 3))
    if r.load_kind is None:
        c.assert_open(terminal_out)
        c.label(
            (281, switched_y + 1), text(c, "Saha ucu açık", "Field terminal open"), 85
        )
        return
    if not (r.load_ports and r.return_terminal and r.return_source):
        raise ValueError(f"DIAGRAM_LOAD_NEEDS_TWO_COMPLETE_PATHS {d.id}")
    load = c.owner(*r.load_ports, kind={"load"})
    c.control_symbols.add(load.id)
    low = switched_y - 28
    load_in, load_out = r.load_ports
    c.port(load_in, (350, switched_y))
    c.port(load_out, (350, low))
    return_in, return_out = c.terminal(r.return_terminal, 264, low)
    c.port(r.return_source, (29, low), (20, low + 8), show_owner=True)
    c.wire(terminal_out, load_in, caption=(276, switched_y + 3), width=69)
    c.wire(load_out, return_out, caption=(276, low + 3), width=69)
    c.wire(return_in, r.return_source, caption=(76, low + 3))
    if r.load_kind == "solenoid":
        coil_shape(c, load, switched_y, low, 350, "solenoid")
        c.shape(load, "solenoid_actuator", (345, low + 6), (355, switched_y - 6))
        role = text(c, "Valf bobini", "Solenoid")
    else:
        mid = (switched_y + low) / 2
        c.circle(load, "indicator", 350, mid, 7)
        c.shape(load, "indicator", (350, switched_y), (350, mid + 7))
        c.shape(load, "indicator", (350, mid - 7), (350, low))
        for sign in (-1, 1):
            c.shape(
                load,
                "indicator",
                (345.05, mid + sign * 4.95),
                (354.95, mid - sign * 4.95),
            )
        role = text(c, "İkaz", "Indicator")
    c.label((363, switched_y - 9), load.tag, 38, size=3)
    c.label((363, switched_y - 16), role, 38)


def field(c, branch, y):
    channel = c.get("channels", branch.channel)
    c.control_channels.add(channel.id)
    if channel.direction not in {"DI", "AI"}:
        raise ValueError(f"DIAGRAM_NEEDS_INPUT {channel.id}")
    plc = c.owner(channel.port, kind={"plc"})
    x_pin, x_terminal = 102, 167
    signal_y = y - 23
    outside, inside = c.terminal(
        branch.signal_terminal, x_terminal, signal_y, outer_first=True
    )
    c.box(plc, "plc_input", 297, signal_y - 17, 397, signal_y + 20)
    c.port(channel.port, (297, signal_y))
    c.label(
        (306, signal_y + 10),
        f"{plc.tag}  {channel.direction}  {channel.address or c.get('ports', channel.port).label}",
        85,
        size=3,
    )
    c.label((306, signal_y - 6), channel.name, 86)
    c.wire(inside, channel.port, caption=(202, signal_y + 4))
    if branch.device_kind == "open":
        if branch.signal or branch.supply or branch.return_supply:
            raise ValueError("OPEN_INPUT_HAS_FIELD_DEVICE")
        c.assert_open(outside)
        c.label((43, signal_y + 2), text(c, "Saha ucu açık", "Field terminal open"), 95)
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
    c.box(d, "field_sensor" if sensor else "field_control", 27, y - 57, x_pin, y + 8)
    c.port(branch.signal, (x_pin, signal_y))
    c.wire(branch.signal, outside, caption=(113, signal_y + 3), width=48)
    c.label((31, y + 14), d.tag, 62, size=3)
    label = {
        "pnp_no": "PNP NO",
        "pulse_sensor": text(c, "Metraj darbesi", "Meter pulse"),
        "sensor": text(c, "Sensör", "Sensor"),
        "pushbutton": text(c, "Buton", "Pushbutton"),
        "stop_contact": text(c, "Acil stop izleme", "Emergency stop indication"),
    }[branch.device_kind]
    c.label((36, y - 44), label, 57)
    c.label((78, signal_y - 4), "OUT" if sensor else text(c, "Sinyal", "Signal"), 24)
    for supply, level, role in (
        (branch.supply, y, "+24 V"),
        (branch.return_supply, y - 49, "0 V"),
    ):
        if supply is None:
            continue
        c.port(supply.port, (x_pin, level))
        outer, inner = c.terminal(supply.terminal, x_terminal, level, outer_first=True)
        c.port(supply.feed, (268, level), (273, level + 4), show_owner=True)
        c.label((78, level - 4), role, 24)
        c.wire(supply.port, outer, caption=(110, level + 3), width=52)
        c.wire(inner, supply.feed, caption=(194, level + 3))
    if branch.device_kind == "pnp_no":
        # Functional sensor mark. The draft does not assign the actual transistor pinout.
        c.shape(d, "pnp_function", (53, y - 6), (53, y - 24))
        c.shape(d, "pnp_function", (53, y - 10), (65, y - 5))
        c.shape(d, "pnp_function", (63, y - 3.4), (58, y - 7.92), (64, y - 8.7))
        c.shape(d, "pnp_function", (53, y - 20), (65, y - 25))
    elif branch.device_kind == "pulse_sensor":
        c.shape(
            d,
            "pulse_function",
            (44, y - 26),
            (50, y - 26),
            (50, y - 11),
            (63, y - 11),
            (63, y - 26),
            (70, y - 26),
        )
    elif not sensor:
        c.shape(
            d,
            "manual_actuator",
            (42, y - 12),
            (66, y - 12),
            (66, y - 16),
            (42, y - 16),
            (42, y - 12),
        )
        for level in range(17, 28, 4):
            c.shape(d, "manual_actuator", (54, y - level), (54, y - level - 2))
        c.label(
            (34, y - 51), text(c, "Kontak tipi belirsiz", "Contact state unknown"), 61
        )


def paired(c, diagram):
    left = c.owner(*diagram.left_ports, kind={"plc", "drive", "network", "custom"})
    right = c.owner(*diagram.right_ports, kind={"drive", "load", "network", "custom"})
    c.device_caption((31, 237), left, "", 117)
    c.device_caption((314, 237), right, "", 91)
    if diagram.rating:
        c.label((314, 223), diagram.rating, 91)
    if diagram.right_kind == "resistor":
        c.control_symbols.add(right.id)
    c.box(left, "paired_device", 30, 110, 121, 219)
    if diagram.right_kind == "resistor":
        coil_shape(c, right, 200, 134, 351, "braking_resistor")
    else:
        c.box(right, "paired_device", 306, 110, 394, 219)
    for i, y in enumerate((200, 134)):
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


def distribution(c, diagram):
    for row, chain in enumerate(diagram.chains):
        if len(chain) < 2:
            raise ValueError(f"DIAGRAM_NEEDS_TERMINAL_CHAIN {diagram.id}")
        y = 225 - row * 49
        spacing = 330 / (len(chain) - 1)
        if spacing < 22:
            raise ValueError(f"TERMINAL_CHAIN_EXCEEDS_SHEET {diagram.id}")
        for i, terminal in enumerate(chain):
            t = c.get("terminals", terminal)
            x = 44 + i * spacing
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
        lane = min(ax, bx) - 15 - step * 5
        c.wire(
            a,
            b,
            (lane, ay),
            (lane, by),
            caption=(min(ax, bx) + 15, (ay + by) / 2),
            width=55,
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
        inner, _ = c.terminal(terminal, 357, y)
        c.wire(port, inner, caption=(302, y + 3), width=50)


def dc_consumers(c, diagram):
    for i, group in enumerate(diagram.groups):
        c.anchors = {}
        d = c.owner(*(row.port for row in group))
        y = 232 - i * 68
        if not 1 <= len(group) <= 5:
            raise ValueError(f"DC_DEVICE_PORT_GROUP_EXCEEDS_SHEET {d.id}")
        c.box(d, "dc_device", 280, y - 55, 397, y + 3)
        c.label((289, y - 6), d.tag, 34, size=3)
        description = d.model or d.description
        if description:
            c.label((321, y - 6), description, 73)
        for j, row in enumerate(group):
            pos = y - 15 - j * 8.5
            c.port(row.feed, (32, pos), (20, pos + 3), show_owner=True)
            c.port(row.port, (280, pos), (290, pos))
            if row.designation:
                c.label((332, pos), row.designation, 61)
            c.wire(row.feed, row.port, caption=(112, pos + 3))


def draw_controls(c, diagram):
    if isinstance(diagram, RelayDiagram):
        for row, branch in enumerate(diagram.circuits):
            c.anchors = {}
            relay(c, branch, 226 - row * 108)
    elif isinstance(diagram, FieldDiagram):
        for row, branch in enumerate(diagram.circuits):
            c.anchors = {}
            field(c, branch, 220 - row * 100)
    elif isinstance(diagram, PairDiagram):
        paired(c, diagram)
    elif isinstance(diagram, DistributionDiagram):
        distribution(c, diagram)
    elif isinstance(diagram, SupplyDiagram):
        supply(c, diagram)
    elif isinstance(diagram, DCConsumers):
        dc_consumers(c, diagram)
    else:
        raise ValueError(f"UNKNOWN_FUNCTIONAL_DIAGRAM {diagram.id}")
