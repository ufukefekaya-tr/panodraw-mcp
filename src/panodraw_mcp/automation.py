"""Functional drive and network templates based on explicit source-bound interfaces."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Annotated, Literal

from pydantic import Field

from .integrity import check_three_phase_feed
from .model import Key, Project, Record, Text, index, required

LINK_PORTS = {
    "ethernet": ("ethernet", "ethernet"),
    "ethercat": ("ethercat_out", "ethercat_in"),
    "motor_feedback": ("feedback_drive", "feedback_motor"),
}
SERIAL_PORTS = ("rs485_d1", "rs485_d0", "rs485_common")
SERIAL_NAMES = ("D1", "D0", "COMMON")


class DrivePort(Record):
    id: Key
    label: Text
    interface: Literal[
        "ethernet",
        "ethercat_in",
        "ethercat_out",
        "rs485_d1",
        "rs485_d0",
        "rs485_common",
    ]


class DriveBranch(Record):
    id: Key
    title: Text
    enclosure: Key
    motor_enclosure: Key | None = None
    source: Key
    kind: Literal["vfd", "servo"]
    line_ports: Annotated[list[Key], Field(min_length=3, max_length=3)]
    pe_port: Key
    protection_tag: Text
    drive_tag: Text
    motor_tag: Text
    communication_ports: list[DrivePort] = Field(default_factory=list)
    motor_cable: Key | None = None
    motor_cores: Annotated[list[Key], Field(min_length=4, max_length=4)] | None = None
    feedback_cable: Key | None = None


def drive_branch(project: Project, req: DriveBranch) -> dict:
    ports = index(project, "ports")
    nets = index(project, "nets")
    devices = index(project, "devices")
    potentials = index(project, "potentials")
    required(index(project, "sources"), req.source, "drive_branch.source")
    port_net = {port: nets[w.net] for w in project.wires for port in (w.a, w.b)}

    def feed(port_id, role):
        port = required(ports, port_id, "drive_branch.feed")
        if (
            port.role != role
            or port_id not in port_net
            or devices[port.device].kind != "supply"
            or potentials[port_net[port_id].potential].role != role
        ):
            raise ValueError(f"SOURCED_SUPPLY_REQUIRED {port_id}")
        return port_net[port_id]

    lines = [feed(port, "line") for port in req.line_ports]
    pe_net = feed(req.pe_port, "pe")
    check_three_phase_feed([potentials[net.potential] for net in lines])
    if req.kind == "vfd" and req.feedback_cable is not None:
        raise ValueError("FEEDBACK_PORT_PAIR_ONLY_FOR_SERVO_TEMPLATE")
    if req.motor_cores and not req.motor_cable:
        raise ValueError("MOTOR_CABLE_REQUIRED_WITH_CORES")

    out = defaultdict(list)
    src = {"source": req.source}
    pfx = req.id
    ac, motor, bond = (f"{pfx}-{suffix}" for suffix in ("ac", "output", "pe"))
    for key, family, name in (
        (ac, "drive_supply", "AC input"),
        (motor, "drive_output", "Motor output"),
        (bond, "drive_bonding", "Protective bonding"),
    ):
        out["functions"].append(
            dict(id=key, family=family, title=f"{req.title} / {name}", **src)
        )
    for suffix, tag, kind, enclosure in (
        ("q", req.protection_tag, "protection", req.enclosure),
        ("d", req.drive_tag, "drive", req.enclosure),
        ("m", req.motor_tag, "motor", req.motor_enclosure or req.enclosure),
    ):
        out["devices"].append(
            dict(
                id=f"{pfx}-{suffix}",
                tag=tag,
                kind=kind,
                enclosure=enclosure,
                description=req.kind.upper() if kind == "drive" else None,
                phase_count=3 if kind == "motor" else None,
                **src,
            )
        )

    def port(owner, label, role, suffix=None, interface=None):
        key = f"{pfx}-{owner}-{suffix or label}"
        out["ports"].append(
            dict(
                id=key,
                device=f"{pfx}-{owner}",
                label=label,
                role=role,
                interface=interface,
                **src,
            )
        )
        return key

    def wire(suffix, function, a, b, net, cable=None, core=None):
        out["wires"].append(
            dict(
                id=f"{pfx}-{suffix}",
                function=function,
                a=a,
                b=b,
                net=net,
                cable=cable,
                core=core,
                **src,
            )
        )

    for pos, (upstream, net, label) in enumerate(
        zip(req.line_ports, lines, "UVW", strict=True), 1
    ):
        qin = port("q", f"L{pos}", "line")
        qout = port("q", f"T{pos}", "line")
        protected = f"{pfx}-protected-{pos}"
        output = f"{pfx}-phase-{label}"
        out["potentials"].append(
            dict(id=output, label=f"{req.drive_tag} {label}", role="line", **src)
        )
        out["nets"].extend(
            (
                dict(id=protected, potential=net.potential, **src),
                dict(id=output, potential=output, **src),
            )
        )
        out["device_paths"].append(
            dict(id=f"{pfx}-q-{pos}", a=qin, b=qout, kind="breaker", **src)
        )
        wire(f"feed-{pos}", ac, upstream, qin, net.id)
        wire(f"rectifier-{pos}", ac, qout, port("d", f"L{pos}", "line"), protected)
        wire(
            f"motor-{label}",
            motor,
            port("d", label, "line"),
            port("m", label, "line"),
            output,
            req.motor_cable,
            req.motor_cores[pos - 1] if req.motor_cores else None,
        )
    wire("drive-earth", bond, req.pe_port, port("d", "PE", "pe"), pe_net.id)
    wire(
        "motor-earth",
        bond,
        req.pe_port,
        port("m", "PE", "pe"),
        pe_net.id,
        req.motor_cable,
        req.motor_cores[3] if req.motor_cores else None,
    )
    for cp in req.communication_ports:
        port("d", cp.label, "data", cp.id, cp.interface)
    if req.kind == "servo":
        enc_in = port("d", "Feedback", "data", "feedback", "feedback_drive")
        enc_out = port("m", "Encoder", "data", "feedback", "feedback_motor")
        if req.feedback_cable:
            segment = CableLink(
                id=f"{pfx}-feedback",
                title=f"{req.title} / Motor feedback",
                source=req.source,
                protocol="motor_feedback",
                a=enc_in,
                b=enc_out,
                cable=req.feedback_cable,
            )
            for key, rows in _link_records(segment).items():
                out[key].extend(rows)
        else:
            out["requirements"].append(
                dict(
                    id=f"{pfx}-feedback-selection",
                    description="Confirm servo motor feedback link",
                    input_needed="Manufacturer connectors and compatible feedback cable",
                    **src,
                )
            )
    out["requirements"].append(
        dict(
            id=f"{pfx}-selection",
            description="Check drive and motor selection",
            input_needed="Manufacturer data, protection and installation requirements",
            **src,
        )
    )
    return dict(out)


class CableLink(Record):
    id: Key
    title: Text
    source: Key
    protocol: Literal["ethernet", "ethercat", "motor_feedback"]
    a: Key
    b: Key
    cable: Key


def _link_records(req: CableLink) -> dict:
    label = {
        "ethernet": "Ethernet",
        "ethercat": "EtherCAT",
        "motor_feedback": "Encoder",
    }[req.protocol]
    root = dict(id=req.id, source=req.source)
    return {
        "functions": [dict(**root, family=req.protocol, title=req.title)],
        "potentials": [dict(**root, label=label, role="data")],
        "nets": [dict(**root, potential=req.id)],
        "wires": [
            dict(
                **root,
                net=req.id,
                function=req.id,
                a=req.a,
                b=req.b,
                medium="cable_link",
                cable=req.cable,
            )
        ],
        "network_segments": [
            dict(
                **root,
                protocol=req.protocol,
                cable=req.cable,
                function=req.id,
                wires=[req.id],
            )
        ],
    }


def cable_link(project: Project, req: CableLink) -> dict:
    return _link_records(req)


class SerialNode(Record):
    d1: Key
    d0: Key
    common: Key


class SerialCable(Record):
    cable: Key
    cores: Annotated[list[Key], Field(min_length=3, max_length=3)] | None = None


class RS485Bus(Record):
    id: Key
    title: Text
    source: Key
    nodes: Annotated[list[SerialNode], Field(min_length=2)]
    segments: list[SerialCable]


def rs485_bus(project: Project, req: RS485Bus) -> dict:
    if len(req.segments) != len(req.nodes) - 1:
        raise ValueError("RS485_REQUIRES_ONE_CABLE_PER_ADJACENT_NODE_PAIR")
    members = [key for node in req.nodes for key in (node.d1, node.d0, node.common)]
    if len(set(members)) != len(members):
        raise ValueError("RS485_DUPLICATE_NODE_PORT")
    used = {port for w in project.wires for port in (w.a, w.b)}
    if used.intersection(members):
        raise ValueError("RS485_NODE_ALREADY_WIRED")
    src = dict(source=req.source)
    out = defaultdict(list)
    out["functions"].append(dict(id=req.id, family="rs485", title=req.title, **src))
    out["requirements"].append(
        dict(
            id=f"{req.id}-termination",
            description="Check RS-485 bus implementation",
            input_needed="Confirm installed termination, bias and equipment-specific signal mapping",
            **src,
        )
    )
    for i, label in enumerate(SERIAL_NAMES, 1):
        key = f"{req.id}-{i}"
        out["potentials"].append(dict(id=key, label=label, role="data", **src))
        out["nets"].append(dict(id=key, potential=key, **src))
    for n, (a, b, spec) in enumerate(
        zip(req.nodes[:-1], req.nodes[1:], req.segments, strict=True), 1
    ):
        ids = []
        for pos, (start, end) in enumerate(
            zip((a.d1, a.d0, a.common), (b.d1, b.d0, b.common), strict=True), 1
        ):
            key = f"{req.id}-s{n}-{pos}"
            ids.append(key)
            out["wires"].append(
                dict(
                    id=key,
                    function=req.id,
                    net=f"{req.id}-{pos}",
                    a=start,
                    b=end,
                    cable=spec.cable,
                    core=spec.cores[pos - 1] if spec.cores else None,
                    **src,
                )
            )
        out["network_segments"].append(
            dict(
                id=f"{req.id}-s{n}",
                protocol="rs485",
                function=req.id,
                wires=ids,
                cable=spec.cable,
                **src,
            )
        )
    return dict(out)


def validate_networks(project: Project, tables: dict):
    """Keep complete connector links and polarity-specific conductive buses distinct."""
    wires = tables["wires"]
    ports = tables["ports"]
    owner = {p.id: p.device for p in ports.values()}
    used = Counter(endpoint for w in project.wires for endpoint in (w.a, w.b))
    segment_wires = set()
    segment_cables = set()
    serial_nodes = defaultdict(list)
    for seg in project.network_segments:
        if seg.cable in segment_cables:
            raise ValueError(f"NETWORK_CABLE_REUSED {seg.id}")
        segment_cables.add(seg.cable)
        required(tables["cables"], seg.cable, f"{seg.id}.cable")
        required(tables["functions"], seg.function, f"{seg.id}.function")
        pairs = []
        for key in seg.wires:
            w = required(wires, key, f"{seg.id}.wire")
            if (
                key in segment_wires
                or w.cable != seg.cable
                or w.function != seg.function
            ):
                raise ValueError(f"NETWORK_WIRE_OWNERSHIP {seg.id} {key}")
            segment_wires.add(key)
            a, b = ports[w.a], ports[w.b]
            if a.device == b.device:
                raise ValueError(f"NETWORK_SELF_LOOP {seg.id}")
            pairs.append((a, b, w))
        if seg.protocol == "rs485":
            expect = [(role, role) for role in SERIAL_PORTS]
            if (
                [(a.interface, b.interface) for a, b, _ in pairs] != expect
                or len({a.device for a, _, _ in pairs}) != 1
                or len({b.device for _, b, _ in pairs}) != 1
                or len({w.net for _, _, w in pairs}) != 3
                or any(w.medium != "conductor" for _, _, w in pairs)
            ):
                raise ValueError(f"RS485_SEGMENT_MISMATCH {seg.id}")
            serial_nodes[seg.function].append(
                (
                    seg.id,
                    tuple(a.id for a, _, _ in pairs),
                    tuple(b.id for _, b, _ in pairs),
                )
            )
        else:
            if len(pairs) != 1:
                raise ValueError(f"ONE_CONNECTOR_LINK_REQUIRED {seg.id}")
            a, b, w = pairs[0]
            if (
                seg.protocol == "motor_feedback"
                and project.schema_version == "panodraw.project/v2"
            ):
                kinds = tables["devices"]
                if kinds[a.device].kind != "drive" or kinds[b.device].kind != "motor":
                    raise ValueError(f"FEEDBACK_OWNER_MISMATCH {seg.id}")

                # Terminal sides keep the conductor net. Compare to the actual
                # motor phase nets, without guessing from the connector name.
                def line_nets(device):
                    return {
                        line.net
                        for line in project.wires
                        for end in (line.a, line.b)
                        if owner[end] == device and ports[end].role == "line"
                    }

                motor = line_nets(b.device)
                feed = line_nets(a.device)
                if motor and feed and not motor <= feed:
                    raise ValueError(f"FEEDBACK_AXIS_MISMATCH {seg.id}")
            if (
                (a.interface, b.interface) != LINK_PORTS[seg.protocol]
                or w.medium != "cable_link"
                or used[a.id] != 1
                or used[b.id] != 1
            ):
                raise ValueError(f"NETWORK_INTERFACE_MISMATCH {seg.id}")
    for function, members in serial_nodes.items():
        nxt = {}
        inbound = set()
        for _, a, b in members:
            if a in nxt or b in inbound:
                raise ValueError(f"RS485_NOT_LINEAR {function}")
            nxt[a] = b
            inbound.add(b)
        starts = set(nxt) - inbound
        if len(starts) != 1:
            raise ValueError(f"RS485_NOT_LINEAR {function}")
        node = starts.pop()
        visited = set()
        device_ids = set()
        while node in nxt and node not in visited:
            visited.add(node)
            device_ids.add(owner[node[0]])
            node = nxt[node]
        device_ids.add(owner[node[0]])
        if len(visited) != len(nxt) or len(device_ids) != len(nxt) + 1:
            raise ValueError(f"RS485_NOT_LINEAR {function}")
        if any(used[p] > 2 for _, a, b in members for p in (*a, *b)):
            raise ValueError(f"RS485_UNDECLARED_BRANCH {function}")
    for w in project.wires:
        if w.id not in segment_wires and (
            w.medium == "cable_link" or w.cable in segment_cables
        ):
            raise ValueError(f"NETWORK_SEGMENT_REQUIRED {w.id}")
