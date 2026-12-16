"""Consistency of new revisions and drafts, independent of v1 archive parsing."""

from __future__ import annotations

import re
from collections import defaultdict
from unicodedata import normalize

from .model import Potential, Project, index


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


def _placeholder(value: str) -> bool:
    return bool(_PLACEHOLDER.search(normalize("NFKC", value).casefold()))


def integrity_issues(p: Project, *, include_unresolved=False) -> dict[str, list[str]]:
    """Return deterministic, object-level failures, including on historical models."""
    issues = defaultdict(set)
    sources = index(p, "sources")
    devices = index(p, "devices")
    ports = index(p, "ports")
    potentials = index(p, "potentials")
    net_potential = {n.id: potentials[n.potential] for n in p.nets}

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
        first = ends.setdefault(frozenset((wire.a, wire.b)), wire.id)
        if first != wire.id:
            issues["DUPLICATE_CONDUCTOR"].update((first, wire.id))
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


def require_integrity(p: Project) -> None:
    failures = integrity_issues(p)
    if failures:
        raise ValueError(
            " | ".join(f"{code} {', '.join(ids)}" for code, ids in failures.items())
        )
