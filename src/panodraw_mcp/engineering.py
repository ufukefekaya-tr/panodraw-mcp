"""Draft calculations, graph diagnostics and repeatable circuit construction."""

from __future__ import annotations

import math
from collections import Counter, defaultdict, deque
from typing import Annotated, Literal

from pydantic import Field

from .briefs import pending_ids
from .integrity import check_three_phase_feed, integrity_issues, manufacturer_claims
from .model import Key, Project, Record, Text, index, required
from .project_codec import ProjectV2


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
    check_three_phase_feed([potentials[nets[net].potential] for net in line_nets])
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
                phase_count=3 if kind == "motor" else None,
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
    potential = required(tables["potentials"], req.potential, "field_link.potential")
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
            dict(
                id=key,
                device=f"{ident}-terminal",
                label=label,
                role=potential.role,
                **params,
            )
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


def graph(p: Project, *, include_proposed=False, typed_edges=False):
    """Use table-qualified IDs when excluding a specific kind of edge.

    Public traces still expose the original wire and terminal IDs.
    """
    adjacency = defaultdict(list)
    for w in p.wires:
        if w.medium == "cable_link" or (
            not include_proposed and w.id in p.proposed_wires
        ):
            continue
        key = ("wire", w.id) if typed_edges else w.id
        adjacency[w.a].append((w.b, key))
        adjacency[w.b].append((w.a, key))
    for t in p.terminals:
        key = ("terminal", t.id) if typed_edges else t.id
        adjacency[t.inner].append((t.outer, key))
        adjacency[t.outer].append((t.inner, key))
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


def rollup(rules: list[dict]) -> str:
    statuses = {rule["status"] for rule in rules}
    for status in ("FAIL", "NOT_RUN", "PASS"):
        if status in statuses:
            return status
    return "NOT_APPLICABLE"


def check(p: Project, scope: str, readback: dict | None = None) -> dict:
    results = []

    def rule(code, status, objects=(), detail=None, **evidence):
        results.append(
            dict(
                code=code,
                status=status,
                objects=list(objects),
                detail=detail,
                **evidence,
            )
        )

    topology = {"all", "connectivity", "electrical"}
    if scope in topology:
        failures = integrity_issues(p, include_unresolved=scope != "connectivity")
        if isinstance(p, ProjectV2):
            from .behavior import holding_test
            from .mechanisms import by_path

            if p.direct_starts:
                from .starter_audit import audit_starters

                issues = audit_starters(p)
                rule(
                    "DIRECT_START_CIRCUITS",
                    "FAIL" if issues else "PASS",
                    [s.request.id for s in p.direct_starts],
                    violations=issues,
                )
            for circuit in p.coupling.holding if p.coupling else []:
                try:
                    report = holding_test(p, circuit)
                except ValueError as exc:
                    rule("HOLDING_LOGIC", "FAIL", [circuit.coil], str(exc))
                else:
                    rule(
                        "HOLDING_LOGIC",
                        report["status"],
                        [circuit.coil],
                        violations=report["violations"],
                    )
            owned = by_path(p)
            devices, ports = index(p, "devices"), index(p, "ports")
            unresolved = sorted(
                path.id
                for path in p.device_paths
                if path.id not in owned
                and (
                    p.coupling is not None
                    or (
                        devices[ports[path.a].device].kind == "protection"
                        and path.kind != "breaker"
                    )
                )
            )
            if unresolved:
                rule(
                    "MECHANISM_UNRESOLVED",
                    "NOT_RUN",
                    unresolved,
                    "A shared operator must be declared before contact behavior is assessed.",
                )
        unassessed = failures.pop("CONTACT_PHASE_UNRESOLVED", [])
        if unassessed:
            rule(
                "CONTACT_PHASE_UNRESOLVED",
                "NOT_RUN",
                unassessed,
                "Distinct line potentials cross a contact without both phase identities.",
            )
        for code, objects in failures.items():
            rule(code, "FAIL", objects)
        by_net = defaultdict(set)
        # Check whether the design itself is broken, while withholding positive
        # continuity claims for a design that still includes proposed wires.
        adjacency = graph(p, include_proposed=True, typed_edges=True)
        pending_wires = p.proposed_wires.intersection(w.id for w in p.wires)
        pending_nets = {w.net for w in p.wires if w.id in pending_wires}
        active_ports = {c.port for c in p.channels if not c.spare}
        pending_io = any(
            w.net in pending_nets and (w.a in active_ports or w.b in active_ports)
            for w in p.wires
        )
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
            "FAIL"
            if disconnected
            else "NOT_RUN"
            if pending_wires
            else "PASS"
            if by_net
            else "NOT_APPLICABLE"
            if p.wires
            else "NOT_RUN",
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
            "FAIL"
            if unwired
            else "NOT_RUN"
            if pending_io
            else "PASS"
            if any(not c.spare for c in p.channels)
            else "NOT_APPLICABLE",
            unwired,
        )
        terms = index(p, "terminals")
        wrong_terminal = []
        for channel in sorted(p.channels, key=lambda c: c.id):
            if not channel.terminal or channel.spare:
                continue
            term = terms[channel.terminal]
            from_plc = reachable(
                adjacency, channel.port, excluded=("terminal", term.id)
            )
            if (
                term.inner not in from_plc
                or term.outer in from_plc
                or term.outer not in wired
            ):
                wrong_terminal.append(channel.id)
        rule(
            "IO_TERMINAL_PATH",
            "FAIL"
            if wrong_terminal
            else "NOT_RUN"
            if pending_io
            else "PASS"
            if any(c.terminal and not c.spare for c in p.channels)
            else "NOT_APPLICABLE",
            wrong_terminal,
        )
    if scope in {"all", "electrical"}:
        if isinstance(p, ProjectV2):
            summary = p.reconciliation()
            if p.migration or summary["proposed_count"] or summary["open_questions"]:
                pending = summary["unresolved"] + [
                    q["id"] for q in summary["open_questions"]
                ]
                rule(
                    "SOURCE_RECONCILIATION",
                    "FAIL"
                    if pending
                    or summary["proposed_count"]
                    or summary["current"] is False
                    else "NOT_RUN",
                    pending,
                    "Archive integrity and typed comparisons do not establish engineering approval.",
                    reconciliation=summary,
                )
            if p.proposed_wires:
                rule(
                    "PROPOSED_INTERFACE_WIRES",
                    "FAIL",
                    sorted(p.proposed_wires),
                    "Review the imported interface proposals before treating these routes as connected.",
                )
            if p.imported.pins:
                rule(
                    "SOURCE_PIN_BINDINGS",
                    "NOT_RUN",
                    [pin.source_port for pin in p.imported.pins],
                    "Pin claims require the original documents and independent verification.",
                )
            degree = Counter(
                end
                for w in p.wires
                if w.medium == "conductor" and w.id not in p.imported.bridges
                for end in (w.a, w.b)
            )
            multiple = {key: n for key, n in sorted(degree.items()) if n > 1}
            caps = {
                cap.port: cap.maximum
                for cap in p.imported.capacities + p.declarations.capacities
            }
            if multiple:
                rule(
                    "PORT_CAPACITY",
                    "FAIL"
                    if any(n > caps[key] for key, n in multiple.items() if key in caps)
                    else "NOT_RUN",
                    list(multiple),
                    "Multiple terminations require independent capacity evidence. Declared limits cannot qualify them.",
                    degree=multiple,
                    declared_limits=caps,
                )
        line_devices = {port.device for port in p.ports if port.role == "line"}
        unresolved_motors = [
            d.id
            for d in p.devices
            if d.kind == "motor"
            and d.service_state == "active"
            and d.phase_count is None
            and d.id in line_devices
        ]
        if unresolved_motors:
            rule(
                "MOTOR_TOPOLOGY_UNASSESSED",
                "NOT_RUN",
                unresolved_motors,
                "No declared motor phase count.",
            )
        sources = index(p, "sources")
        claims = []
        for subject, key in manufacturer_claims(p):
            source = sources.get(key)
            invalid = (
                subject in failures.get("MANUFACTURER_EVIDENCE_REQUIRED", ())
                or subject in failures.get("PLACEHOLDER_CLAIM", ())
                or key in failures.get("MANUFACTURER_DOCUMENT_SHA256_REQUIRED", ())
                or (
                    subject.startswith("channels/")
                    and subject.split("/")[1]
                    in failures.get("INVALID_CHANNEL_ADDRESS", ())
                )
            )
            claims.append(
                dict(
                    subject=subject,
                    source=key,
                    document_sha256=source.document_sha256 if source else None,
                    claim_status="INVALID" if invalid else "DECLARED_UNVERIFIED",
                )
            )
        if claims:
            rule(
                "MANUFACTURER_CLAIMS",
                "FAIL"
                if any(c["claim_status"] == "INVALID" for c in claims)
                else "NOT_RUN",
                [c["subject"] for c in claims],
                "A document locator and hash identify a declaration. The document and its claims remain independently unverified.",
                claims=claims,
            )
        missing_power_data = [
            pot.id
            for pot in p.potentials
            if (pot.role == "line" and not pot.phase)
            or (
                pot.role in {"line", "neutral", "positive", "return"}
                and (pot.voltage_v is None or not pot.current_type)
            )
        ]
        if missing_power_data:
            rule(
                "POWER_DATA_INCOMPLETE",
                "NOT_RUN",
                sorted(missing_power_data),
                "Unknown nominal potentials and phase identities cannot be inferred from text.",
            )
        unknown = [r.id for r in p.requirements if r.input_needed] + pending_ids(p)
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
        verified = (
            readback is not None
            and readback.get("status") == "PASS"
            and readback.get("current") is True
        )
        rule(
            "DRAWING_READBACK",
            "PASS" if verified else "FAIL" if readback is not None else "NOT_RUN",
            detail="Verified package integrity"
            if verified
            else "Supply a current build ID",
            basis="artifact",
        )
    if scope in {"all", "release"}:
        rule(
            "MANUFACTURING_RELEASE",
            "NOT_RUN",
            detail="This version produces review drafts",
        )
    return dict(
        scope=scope,
        profile="panodraw.functional/v1",
        construction_release=False,
        status=rollup(results),
        rules=results,
    )


PositiveMagnitude = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class MotorRange(Record):
    reference: Text
    min_voltage_v: PositiveMagnitude
    max_voltage_v: PositiveMagnitude
    min_output_kw: PositiveMagnitude
    max_output_kw: PositiveMagnitude
    phases: Literal[1, 3]


class MotorCurrent(Record):
    output_kw: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    voltage_v: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    power_factor: Annotated[float, Field(gt=0, le=1)]
    efficiency: Annotated[float, Field(gt=0, le=1)]
    phases: Literal[1, 3]
    equipment_range: MotorRange | None = None


def estimate_scope(p: MotorCurrent):
    limits = p.equipment_range
    if not limits:
        return dict(status="NOT_RUN", reason="NO_EQUIPMENT_RANGE")
    if (
        limits.min_voltage_v > limits.max_voltage_v
        or limits.min_output_kw > limits.max_output_kw
    ):
        raise ValueError("INVALID_EQUIPMENT_RANGE")
    within = (
        limits.min_voltage_v <= p.voltage_v <= limits.max_voltage_v
        and limits.min_output_kw <= p.output_kw <= limits.max_output_kw
        and p.phases == limits.phases
    )
    return dict(
        status="PASS" if within else "FAIL",
        basis="declared_range",
        reference=limits.reference,
    )


def motor_current(p: MotorCurrent) -> float:
    factor = math.sqrt(3) if p.phases == 3 else 1
    denominator = factor * p.voltage_v * p.power_factor * p.efficiency
    if not denominator or not math.isfinite(denominator):
        raise ValueError("CURRENT_ESTIMATE_OUT_OF_RANGE")
    result = 1000 * p.output_kw / denominator
    if not math.isfinite(result) or result <= 0:
        raise ValueError("CURRENT_ESTIMATE_OUT_OF_RANGE")
    return round(result, 6) or result
