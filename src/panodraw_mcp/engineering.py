"""Draft calculations, graph diagnostics and repeatable circuit construction."""

from __future__ import annotations

import math
from collections import defaultdict, deque
from typing import Annotated, Literal

from pydantic import Field

from .model import Key, Project, Record, Text, index, required


class MotorFeeder(Record):
    id: Key
    title: Text
    enclosure: Key
    source: Key
    line_ports: Annotated[list[Key], Field(min_length=3, max_length=3)]
    pe_port: Key
    breaker_tag: Text
    controller_tag: Text
    motor_tag: Text


def motor_feeder(project: Project, req: MotorFeeder) -> dict:
    """A functional three-phase power branch. Part selection remains open."""
    ports = index(project, "ports")
    devices = index(project, "devices")
    required(index(project, "sources"), req.source, "motor_feeder.source")
    port_net = {}
    for wire in project.wires:
        for port in (wire.a, wire.b):
            port_net[port] = wire.net
    nets = index(project, "nets")
    potentials = index(project, "potentials")

    def supply_net(port_id: str, role: str) -> str:
        port = required(ports, port_id, "motor_feeder.supply_port")
        if (
            devices[port.device].kind != "supply"
            or port.role != role
            or port_id not in port_net
        ):
            raise ValueError(f"SUPPLIED_NET_REQUIRED {port_id}")
        net = nets[port_net[port_id]]
        if potentials[net.potential].role != role:
            raise ValueError(f"SUPPLIED_NET_ROLE_MISMATCH {port_id}")
        return net.id

    line_nets = [supply_net(port, "line") for port in req.line_ports]
    if len({nets[net].potential for net in line_nets}) != 3:
        raise ValueError("THREE_DISTINCT_LINE_POTENTIALS_REQUIRED")
    pe_net = supply_net(req.pe_port, "pe")
    params = {"source": req.source}
    out = defaultdict(list)
    out["functions"].append(
        dict(id=req.id, family="motor_power", title=req.title, **params)
    )
    for suffix, tag, kind in (
        ("breaker", req.breaker_tag, "protection"),
        ("controller", req.controller_tag, "contactor"),
        ("motor", req.motor_tag, "motor"),
    ):
        out["devices"].append(
            dict(
                id=f"{req.id}-{suffix}",
                tag=tag,
                kind=kind,
                enclosure=req.enclosure,
                **params,
            )
        )

    def add_port(device, name, role):
        key = f"{req.id}-{device}-{name}"
        out["ports"].append(
            dict(id=key, device=f"{req.id}-{device}", label=name, role=role, **params)
        )
        return key

    def add_wire(a, b, net, suffix):
        out["wires"].append(
            dict(id=f"{req.id}-{suffix}", a=a, b=b, net=net, function=req.id, **params)
        )

    for phase, (supply_port, net) in enumerate(
        zip(req.line_ports, line_nets, strict=True), 1
    ):
        entering = add_port("breaker", f"L{phase}", "line")
        leaving = add_port("breaker", f"T{phase}", "line")
        contact_in = add_port("controller", f"L{phase}", "line")
        contact_out = add_port("controller", f"T{phase}", "line")
        motor = add_port("motor", ("U", "V", "W")[phase - 1], "line")
        out["device_paths"].append(
            dict(
                id=f"{req.id}-breaker-path-{phase}",
                a=entering,
                b=leaving,
                kind="breaker",
                **params,
            )
        )
        out["device_paths"].append(
            dict(
                id=f"{req.id}-controller-path-{phase}",
                a=contact_in,
                b=contact_out,
                kind="normally_open",
                **params,
            )
        )
        branch_net = f"{req.id}-protected-{phase}"
        load_net = f"{req.id}-load-{phase}"
        out["nets"].extend(
            dict(id=key, potential=nets[net].potential, **params)
            for key in (branch_net, load_net)
        )
        add_wire(supply_port, entering, net, f"source-{phase}")
        add_wire(leaving, contact_in, branch_net, f"protection-{phase}")
        add_wire(contact_out, motor, load_net, f"motor-{phase}")
    add_wire(req.pe_port, add_port("motor", "PE", "pe"), pe_net, "protective-earth")
    out["requirements"].append(
        dict(
            id=f"{req.id}-ratings",
            description="Confirm motor, switching and protection ratings",
            input_needed="Motor and protection datasheets and engineering selections",
            **params,
        )
    )
    return dict(out)


class FieldLink(Record):
    id: Key
    title: Text
    source: Key
    direction: Literal["DI", "DO", "AI", "AO"]
    field_port: Key
    plc_port: Key
    strip: Key
    terminal_position: Text
    potential: Key
    cable: Key | None = None
    core: Key | None = None


def field_link(project: Project, req: FieldLink) -> dict:
    """Connect two explicitly selected ports through a feedthrough terminal."""
    tables = {
        key: index(project, key)
        for key in ("devices", "ports", "strips", "potentials", "sources")
    }
    required(tables["sources"], req.source, "field_link.source")
    plc = required(tables["ports"], req.plc_port, "field_link.plc_port")
    external = required(tables["ports"], req.field_port, "field_link.field_port")
    if plc.id == external.id or tables["devices"][plc.device].kind != "plc":
        raise ValueError("FIELD_LINK_REQUIRES_PLC_AND_FIELD_PORT")
    strip = required(tables["strips"], req.strip, "field_link.strip")
    required(tables["potentials"], req.potential, "field_link.potential")
    other_nets = {w.net for w in project.wires if {w.a, w.b} & {plc.id, external.id}}
    if other_nets or any(c.port == plc.id for c in project.channels):
        raise ValueError("FIELD_LINK_ENDPOINT_ALREADY_USED")
    ident = req.id
    inner, outer = f"{ident}-inner", f"{ident}-outer"
    params = {"source": req.source}
    return {
        "devices": [
            dict(
                id=f"{ident}-terminal",
                tag=f"{strip.tag}:{req.terminal_position}",
                kind="terminal",
                enclosure=strip.enclosure,
                **params,
            )
        ],
        "ports": [
            dict(id=key, device=f"{ident}-terminal", label=label, **params)
            for key, label in ((inner, "IN"), (outer, "OUT"))
        ],
        "terminals": [
            dict(
                id=f"{ident}-terminal",
                strip=strip.id,
                position=req.terminal_position,
                inner=inner,
                outer=outer,
                **params,
            )
        ],
        "functions": [
            dict(
                id=ident,
                family=f"plc_{req.direction.lower()}",
                title=req.title,
                **params,
            )
        ],
        "nets": [dict(id=ident, potential=req.potential, **params)],
        "channels": [
            dict(
                id=ident,
                port=plc.id,
                direction=req.direction,
                name=req.title,
                terminal=f"{ident}-terminal",
                **params,
            )
        ],
        "wires": [
            dict(
                id=f"{ident}-cabinet",
                a=plc.id,
                b=inner,
                net=ident,
                function=ident,
                **params,
            ),
            dict(
                id=f"{ident}-field",
                a=outer,
                b=external.id,
                net=ident,
                function=ident,
                cable=req.cable,
                core=req.core,
                **params,
            ),
        ],
    }


def graph(p: Project):
    adjacency = defaultdict(list)
    for w in p.wires:
        if w.medium == "cable_link":
            continue
        adjacency[w.a].append((w.b, w.id))
        adjacency[w.b].append((w.a, w.id))
    for t in p.terminals:
        adjacency[t.inner].append((t.outer, t.id))
        adjacency[t.outer].append((t.inner, t.id))
    return {k: sorted(v) for k, v in adjacency.items()}


def reachable(adjacency, start, excluded=None):
    queue = deque([start])
    paths = {start: None}
    while queue:
        current = queue.popleft()
        for other, link in adjacency.get(current, []):
            if other not in paths and link != excluded:
                queue.append(other)
                paths[other] = (current, link)
    return paths


def check(p: Project, scope: str) -> dict:
    results = []

    def rule(code, status, objects=(), detail=None):
        results.append(
            dict(code=code, status=status, objects=list(objects), detail=detail)
        )

    topology = {"all", "connectivity", "electrical"}
    if scope in topology:
        by_net = defaultdict(set)
        adjacency = graph(p)
        for w in p.wires:
            if w.medium == "conductor":
                by_net[w.net].update((w.a, w.b))
        disconnected = [
            k
            for k, v in sorted(by_net.items())
            if not v <= reachable(adjacency, min(v)).keys()
        ]
        rule(
            "NET_CONTINUITY",
            "FAIL" if disconnected else "PASS" if p.wires else "NOT_RUN",
            disconnected,
        )
        wired = {
            endpoint
            for w in p.wires
            if w.medium == "conductor"
            for endpoint in (w.a, w.b)
        }
        unwired = sorted(
            c.id for c in p.channels if not c.spare and c.port not in wired
        )
        rule(
            "ACTIVE_IO_WIRED",
            "FAIL" if unwired else "PASS" if p.channels else "NOT_APPLICABLE",
            unwired,
        )
        terms = index(p, "terminals")
        wrong_terminal = []
        for channel in sorted(p.channels, key=lambda c: c.id):
            if not channel.terminal or channel.spare:
                continue
            term = terms[channel.terminal]
            from_plc = reachable(adjacency, channel.port, excluded=term.id)
            if (
                term.inner not in from_plc
                or term.outer in from_plc
                or term.outer not in wired
            ):
                wrong_terminal.append(channel.id)
        rule(
            "IO_TERMINAL_PATH",
            "FAIL" if wrong_terminal else "PASS" if p.channels else "NOT_APPLICABLE",
            wrong_terminal,
        )
    if scope in {"all", "electrical"}:
        unknown = [r.id for r in p.requirements if r.input_needed]
        unknown += [x.id for x in p.ports if x.physical_pin is None]
        unknown += [x.id for x in p.channels if not x.spare and x.address is None]
        unknown += [
            x.id for x in p.wires if x.medium == "conductor" and x.cable and not x.core
        ]
        rule(
            "ENGINEERING_EVIDENCE",
            "FAIL" if unknown else "NOT_RUN",
            sorted(set(unknown)),
            "Open inputs and functional ports must be resolved before engineering qualification",
        )
        rule("PROTECTION_AND_SIZING", "NOT_RUN")
    if scope in {"all", "safety"}:
        rule("SAFETY_QUALIFICATION", "NOT_RUN")
    if scope in {"all", "layout"}:
        rule("PHYSICAL_PANEL_LAYOUT", "NOT_RUN")
    if scope in {"all", "drawing"}:
        rule("DRAWING_READBACK", "NOT_RUN", detail="Use verify with a build ID")
    if scope in {"all", "release"}:
        rule(
            "MANUFACTURING_RELEASE",
            "NOT_RUN",
            detail="This version produces review drafts",
        )
    statuses = {r["status"] for r in results}
    return dict(
        scope=scope,
        profile="panodraw.functional/v1",
        construction_release=False,
        status="FAIL"
        if "FAIL" in statuses
        else "NOT_RUN"
        if "NOT_RUN" in statuses
        else "PASS"
        if "PASS" in statuses
        else "NOT_APPLICABLE",
        rules=results,
    )


class MotorCurrent(Record):
    output_kw: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    voltage_v: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    power_factor: Annotated[float, Field(gt=0, le=1)]
    efficiency: Annotated[float, Field(gt=0, le=1)]
    phases: Literal[1, 3]


def motor_current(p: MotorCurrent) -> float:
    factor = math.sqrt(3) if p.phases == 3 else 1
    return round(
        1000 * p.output_kw / (factor * p.voltage_v * p.power_factor * p.efficiency), 6
    )
