"""Consistency of new revisions and drafts, independent of v1 archive parsing."""

from __future__ import annotations

import re
from collections import defaultdict
from math import isclose
from unicodedata import normalize

from .model import Potential, Project, index
from .project_codec import ImportedFacts, ProjectV2
from .symbols import Symbols


def number_key(value: str) -> str:
    """Compare physical numbers numerically without changing the printed string."""
    return value.lstrip("0") or "0"


def check_three_phase_feed(lines: list[Potential]) -> None:
    if len({p.id for p in lines}) != 3:
        raise ValueError("THREE_DISTINCT_LINE_POTENTIALS_REQUIRED")
    phases = [p.phase.casefold() for p in lines if p.phase]
    if len(set(phases)) != len(phases):
        raise ValueError("DUPLICATE_FEED_PHASE " + ", ".join(p.id for p in lines))
    if len({p.voltage_v for p in lines if p.voltage_v is not None}) > 1:
        raise ValueError("VOLTAGE_MISMATCH " + ", ".join(p.id for p in lines))


def manufacturer_claims(p: Project):
    for device in p.devices:
        if device.manufacturer or device.model:
            yield f"devices/{device.id}", device.part_source or device.source
    for port in p.ports:
        if port.physical_pin:
            yield f"ports/{port.id}", port.pin_source
    sources = index(p, "sources")
    for channel in p.channels:
        if (
            channel.address_source
            and sources[channel.address_source].kind == "manufacturer"
        ):
            yield f"channels/{channel.id}", channel.address_source


_PLACEHOLDER = re.compile(
    r"(?<![^\W_])(?:\?|tbd|tbc|pin\s*\?|cn\s*\?|unknown|unverified|n/a)(?![^\W_])"
)
_VOLTAGE_CAPTION = re.compile(r"\s*([+-]?\s*\d+(?:[.,]\d+)?)\s*V\s*(AC|DC)?\s*", re.I)


def _placeholder(value: str) -> bool:
    return bool(_PLACEHOLDER.search(normalize("NFKC", value).casefold()))


def _voltage_caption_conflict(caption, potential):
    if caption is None:
        return False
    match = _VOLTAGE_CAPTION.fullmatch(caption)
    if match is None:
        return False
    value, current = match.groups()
    magnitude = abs(float(value.replace(" ", "").replace(",", ".")))
    return (
        potential.voltage_v is not None
        and not isclose(potential.voltage_v, magnitude)
        or current is not None
        and potential.current_type is not None
        and current.casefold() != potential.current_type
    )


def _declarations(p: ProjectV2, issues, ports, sources):
    if not p.migration and p.imported != ImportedFacts():
        issues["ORPHAN_IMPORTED_FACTS"].add(p.id)
    if p.imported.source_classes.keys() & p.declarations.source_classes.keys():
        issues["IMMUTABLE_SOURCE_CLASS"].add(p.id)
    classified = p.imported.source_classes | p.declarations.source_classes
    for key in classified:
        if key not in sources:
            issues["UNKNOWN_SOURCE_CLASS"].add(key)
    used = set()
    for q in p.imported.requirements + p.declarations.requirements:
        if q.source not in sources or q.id in used:
            issues["INVALID_SOURCE_REQUIREMENT"].add(q.id)
        used.add(q.id)
    used.clear()
    for cap in p.imported.capacities + p.declarations.capacities:
        if (
            cap.port not in ports
            or cap.port in used
            or cap.source not in sources
            or sources[cap.source].kind != "manufacturer"
            or cap.source in classified
        ):
            issues["INVALID_CAPACITY_DECLARATION"].add(cap.port)
        used.add(cap.port)
    used = {w.id for w in p.wires} | {n.id for n in p.network_segments}
    for proposal in p.imported.proposals + p.declarations.proposals:
        if proposal.id in used or proposal.a == proposal.b:
            issues["PROPOSED_INTERFACE_CONFLICT"].add(proposal.id)
        used.add(proposal.id)
    for proposal in p.declarations.proposals:
        if any(
            x not in ports or ports[x].role != "data" for x in (proposal.a, proposal.b)
        ) or proposal.net not in index(p, "nets"):
            issues["UNKNOWN_PROPOSED_ENDPOINT"].add(proposal.id)
    terminal_sides = {x for t in p.terminals for x in (t.inner, t.outer)}
    wires = index(p, "wires")
    for key in p.imported.bridges:
        wire = wires.get(key)
        if (
            not wire
            or not {wire.a, wire.b} <= terminal_sides
            or wire.medium != "conductor"
            or wire.number
        ):
            issues["INVALID_TERMINAL_BRIDGE"].add(key)
    for pin in p.imported.pins:
        if (
            pin.source not in sources
            or sources[pin.source].document_sha256 != pin.document_sha256
            or pin.source in classified
        ):
            issues["PIN_SOURCE_MISMATCH"].add(pin.source_port)
        if pin.port and (
            pin.port not in ports
            or ports[pin.port].device != pin.device
            or ports[pin.port].physical_pin not in (None, pin.pin)
        ):
            issues["PIN_TARGET_MISMATCH"].add(pin.source_port)
    for subject, key in manufacturer_claims(p):
        if key in classified:
            issues["DERIVED_MANUFACTURER_CLAIM"].add(subject)

    # Local expansion modules share a CPU address space. An Ethernet cable
    # between independent controllers does not merge those spaces.
    owner = {}

    def root(device):
        while device in owner:
            device = owner[device]
        return device

    for bus in [*p.imported.module_buses, *p.declarations.module_buses]:
        first = root(bus.devices[0])
        for device in bus.devices[1:]:
            other = root(device)
            if other != first:
                owner[other] = first
    assigned = {}
    for channel in p.channels:
        if not channel.address:
            continue
        if any(
            c.get(channel.address_source) in {"derived", "reference"}
            for c in (p.imported.source_classes, p.declarations.source_classes)
        ):
            issues["ADDRESS_EVIDENCE_REQUIRED"].add(channel.id)
        key = root(ports[channel.port].device), channel.address.casefold()
        previous = assigned.setdefault(key, channel.id)
        if previous != channel.id:
            issues["MODULE_BUS_ADDRESS_CONFLICT"].update((previous, channel.id))


def integrity_issues(p: Project, *, include_unresolved=False) -> dict[str, list[str]]:
    """Return deterministic, object-level failures, including on historical models."""
    issues = defaultdict(set)
    sources = index(p, "sources")
    devices = index(p, "devices")
    ports = index(p, "ports")
    potentials = index(p, "potentials")
    net_potential = {n.id: potentials[n.potential] for n in p.nets}
    for potential in potentials.values():
        if _voltage_caption_conflict(potential.label, potential):
            issues["VOLTAGE_CAPTION_CONFLICT"].add(f"potentials/{potential.id}")
    for net in p.nets:
        if _voltage_caption_conflict(net.label, net_potential[net.id]):
            issues["VOLTAGE_CAPTION_CONFLICT"].add(f"nets/{net.id}")
    if isinstance(p, ProjectV2):
        _declarations(p, issues, ports, sources)
        if p.symbols is not None:
            try:
                Symbols(p).validate()
            except ValueError as e:
                code, _, subject = str(e).partition(" ")
                issues[code].add(subject or p.id)

    for src in p.sources:
        if src.kind == "manufacturer" and (
            not src.document_sha256 or src.document_sha256 == "0" * 64
        ):
            issues["MANUFACTURER_DOCUMENT_SHA256_REQUIRED"].add(src.id)
    brand_only = {
        f"devices/{d.id}" for d in p.devices if d.manufacturer and not d.model
    }
    for subject, key in manufacturer_claims(p):
        if subject in brand_only and sources[key].kind == "user_decision":
            continue
        if sources[key].kind != "manufacturer":
            issues["MANUFACTURER_EVIDENCE_REQUIRED"].add(subject)

    for table, fields in (
        ("ports", ("physical_pin",)),
        ("devices", ("manufacturer", "model")),
        ("channels", ("address",)),
    ):
        for record in getattr(p, table):
            if any(
                _placeholder(value)
                for field in fields
                if (value := getattr(record, field))
            ):
                issues["PLACEHOLDER_CLAIM"].add(f"{table}/{record.id}")

    for ch in p.channels:
        if not ch.address:
            continue
        # v1 already checks case-insensitive uniqueness within each PLC.
        if not ch.address.isascii() or any(c.isspace() for c in ch.address):
            issues["INVALID_CHANNEL_ADDRESS"].add(ch.id)
        if sources[ch.address_source].kind not in {"user_decision", "manufacturer"}:
            issues["ADDRESS_EVIDENCE_REQUIRED"].add(ch.id)

    for potential in p.potentials:
        if potential.phase and potential.role != "line":
            issues["PHASE_REQUIRES_LINE"].add(potential.id)
    for port in p.ports:
        if port.pe_origin and (
            port.role != "pe" or devices[port.device].kind not in {"supply", "boundary"}
        ):
            issues["INVALID_PE_ORIGIN"].add(port.id)

    for table in ("potentials", "ports"):
        for item in getattr(p, table):
            if (item.current_type == "ac" and item.role in {"positive", "return"}) or (
                item.current_type == "dc" and item.role in {"line", "neutral"}
            ):
                issues["CURRENT_TYPE_ROLE_MISMATCH"].add(f"{table}/{item.id}")

    ends = {}
    numbers = {}
    at_port = {}
    net_voltages = defaultdict(set)
    net_currents = defaultdict(set)
    for wire in p.wires:
        if wire.medium != "conductor":
            continue
        # A second number alone is not a second physical lead. V2 can
        # distinguish separately assigned conductors by unique cable cores.
        first_wire = ends.setdefault(frozenset((wire.a, wire.b)), wire)
        if first_wire.id != wire.id and not (
            isinstance(p, ProjectV2)
            and first_wire.core
            and wire.core
            and first_wire.core != wire.core
            and first_wire.cable
            and wire.cable
        ):
            issues["DUPLICATE_CONDUCTOR"].update((first_wire.id, wire.id))
        if wire.number is not None:
            first = numbers.setdefault(number_key(wire.number), wire.id)
            if first != wire.id:
                issues["DUPLICATE_WIRE_NUMBER"].update((first, wire.id))
        potential = net_potential[wire.net]
        if potential.voltage_v is not None:
            net_voltages[wire.net].add(potential.voltage_v)
        if potential.current_type:
            net_currents[wire.net].add(potential.current_type)
        for endpoint in (wire.a, wire.b):
            port = ports[endpoint]
            at_port[endpoint] = wire.net
            if port.role != potential.role:
                issues["POTENTIAL_ROLE_MISMATCH"].update((wire.id, endpoint))
            if port.voltage_v is not None:
                net_voltages[wire.net].add(port.voltage_v)
            if port.current_type:
                net_currents[wire.net].add(port.current_type)

    for net, values in net_voltages.items():
        if len(values) > 1:
            issues["VOLTAGE_MISMATCH"].add(net)
    for net, currents in net_currents.items():
        if len(currents) > 1:
            issues["CURRENT_TYPE_MISMATCH"].add(net)
    by_device = defaultdict(list)
    dc_by_device = defaultdict(list)
    for port in p.ports:
        if port.role == "line":
            by_device[port.device].append(port.id)
        elif port.role in {"positive", "return"}:
            dc_by_device[port.device].append(port)
    for device in p.devices:
        if device.kind != "motor":
            continue
        lines = by_device[device.id]
        connected = [at_port[x] for x in lines if x in at_port]
        dc = dc_by_device[device.id]
        wired_dc = [port for port in dc if port.id in at_port]
        if device.service_state == "unused":
            if connected or wired_dc:
                issues["UNUSED_MOTOR_CONNECTED"].add(device.id)
            continue
        if dc:
            if lines or device.phase_count is not None:
                issues["MOTOR_MIXED_FEED"].add(device.id)
            elif len(wired_dc) != len(dc) or {port.role for port in wired_dc} != {
                "positive",
                "return",
            }:
                issues["MOTOR_FEED_INCOMPLETE"].add(device.id)
            continue
        if (
            not connected
            or len(connected) != len(lines)
            or (device.phase_count and len(connected) != device.phase_count)
        ):
            issues["MOTOR_FEED_INCOMPLETE"].add(device.id)
            continue
        supplies = [net_potential[n] for n in connected]
        phases = [pot.phase.casefold() for pot in supplies if pot.phase]
        if len(set(phases)) != len(phases) or len({p.id for p in supplies}) != len(
            supplies
        ):
            issues["MOTOR_PHASE_CONFLICT"].add(device.id)
        if len(set().union(*(net_voltages[n] for n in connected))) > 1:
            issues["MOTOR_VOLTAGE_MISMATCH"].add(device.id)
        if len(set().union(*(net_currents[n] for n in connected))) > 1:
            issues["MOTOR_CURRENT_TYPE_MISMATCH"].add(device.id)
    for path in p.device_paths:
        if path.kind == "coil" or path.a not in at_port or path.b not in at_port:
            continue
        a, b = at_port[path.a], at_port[path.b]
        left, right = net_potential[a], net_potential[b]
        if len(net_voltages[a] | net_voltages[b]) > 1:
            issues["VOLTAGE_MISMATCH"].add(path.id)
        if len(net_currents[a] | net_currents[b]) > 1:
            issues["CURRENT_TYPE_MISMATCH"].add(path.id)
        if left.role == right.role == "line" and left.id != right.id:
            if not left.phase or not right.phase:
                if include_unresolved:
                    issues["CONTACT_PHASE_UNRESOLVED"].add(path.id)
            elif left.phase.casefold() != right.phase.casefold():
                issues["CONTACT_PHASE_MISMATCH"].add(path.id)
        elif left.role != right.role and (
            {left.role, right.role} & {"line", "neutral", "pe", "data"}
            or {left.role, right.role} == {"positive", "return"}
        ):
            issues["CONTACT_ROLE_MISMATCH"].add(path.id)
    return {code: sorted(ids) for code, ids in sorted(issues.items())}


def require_claim_continuity(original: Project, current: Project) -> None:
    """Never detach immutable source claims from the objects they describe."""
    if not isinstance(current, ProjectV2):
        return
    if current.proposed_wires:
        previous = index(original, "wires")
        wires = index(current, "wires")

        def edge(wire):
            return wire.net, frozenset((wire.a, wire.b))

        protected = set()
        for key in sorted(current.proposed_wires):
            a, b = previous.get(key), wires.get(key)
            if not a or not b or edge(a) != edge(b) or b.medium != a.medium:
                raise ValueError(f"PROPOSED_WIRE_MISMATCH {key}")
            protected.add(edge(a))
        for wire in current.wires:
            old = previous.get(wire.id)
            if edge(wire) in protected and (not old or edge(old) != edge(wire)):
                raise ValueError(f"PROPOSED_WIRE_CONFLICT {wire.id}")
    if not current.imported.pins:
        return
    before = index(original, "devices")
    after = index(current, "devices")
    ports = index(current, "ports")
    sources = index(current, "sources")
    claimed = {
        (port.device, port.physical_pin.casefold()): port.id
        for port in current.ports
        if port.physical_pin
    }
    for pin in current.imported.pins:
        a, b = before.get(pin.device), after.get(pin.device)
        if not a or not b or (a.manufacturer, a.model) != (b.manufacturer, b.model):
            raise ValueError(f"PIN_DEVICE_MODEL_MISMATCH {pin.device}")
        doc = sources.get(pin.source)
        if (
            not doc
            or doc.kind != "manufacturer"
            or doc.document_sha256 != pin.document_sha256
        ):
            raise ValueError(f"PIN_SOURCE_MISMATCH {pin.source_port}")
        owner = claimed.get((pin.device, pin.pin.casefold()))
        if owner is not None and owner != pin.port:
            raise ValueError(f"PIN_TARGET_CONFLICT {pin.source_port}")
        if pin.open:
            continue
        port = ports.get(pin.port)
        if (
            not port
            or port.device != pin.device
            or (
                (port.physical_pin, port.pin_source)
                not in ((None, None), (pin.pin, pin.source))
            )
        ):
            raise ValueError(f"PIN_TARGET_MISMATCH {pin.source_port}")


def require_integrity(p: Project) -> None:
    failures = integrity_issues(p)
    if failures:
        guidance = {
            "ADDRESS_EVIDENCE_REQUIRED": "Provide a user_decision or manufacturer source for each address, or omit both address and address_source.",
            "INVALID_CAPACITY_DECLARATION": "Check for a unique existing port and unclassified manufacturer evidence. Omit unsupported capacity claims.",
        }
        messages = [f"{code} {', '.join(ids)}" for code, ids in failures.items()]
        messages.extend(guidance[code] for code in failures if code in guidance)
        raise ValueError(" | ".join(messages))
