"""Typed source comparisons. Declaration, structural match and approval stay separate."""

from collections import defaultdict
from typing import Annotated, Literal

from pydantic import Field

from .model import Digest, Key, Record, Text, index, required, unique
from .project_codec import (
    ImportedFacts,
    NetIntent,
    PinBinding,
    PortCapacity,
    ProposedInterface,
    SourceQuestion,
)


class WireExpectation(Record):
    kind: Literal["wire"]
    a: str
    b: str


class PinExpectation(Record):
    kind: Literal["pin"]
    binding: str
    source: Key
    port: Key | None = None
    open: bool = False


class LinkExpectation(Record):
    kind: Literal["link"]
    protocol: Text


class NetExpectation(Record):
    kind: Literal["net_intent"]


class MappingRow(Record):
    pointer: str
    disposition: Literal["mapped", "alias", "archived", "unresolved", "proposed"]
    target: str | None = None
    reason: Text
    expect: (
        Annotated[
            WireExpectation | PinExpectation | LinkExpectation | NetExpectation,
            Field(discriminator="kind"),
        ]
        | None
    ) = None


class Mapping(Record):
    schema_version: Literal["panodraw.mapping/v1"]
    source_sha256: Digest
    document_source: Key | None = None
    rows: list[MappingRow] = Field(min_length=1)
    capacities: list[PortCapacity] = Field(default_factory=list)
    source_classes: dict[Key, Literal["derived", "reference", "user_decision"]] = Field(
        default_factory=dict
    )
    requirements: list[SourceQuestion] = Field(default_factory=list)


def _key(pointer):
    return pointer.rsplit("/", 1)[-1].replace("~1", "/").replace("~0", "~")


def _target(row, table):
    if not row.target or not row.target.startswith(f"/{table}/"):
        raise ValueError(f"EXPECTED_{table.upper()}_TARGET {row.pointer}")
    return _key(row.target)


def _wire(p, row, members, data, lookup):
    target = _target(row, "wires")
    wire = p["wires"][target]
    # A split wire forms one simple contiguous path. Every source segment must
    # belong to this group and use the same mapped net.
    graph = defaultdict(list)
    endpoints = {}
    for member in members:
        raw = data[member.pointer]
        if not isinstance(raw, dict) or any(
            not isinstance(raw.get(k), str) for k in ("from", "to", "net_id")
        ):
            raise ValueError(f"INVALID_WIRE_FRAGMENT {member.pointer}")
        if lookup["nets"].get(raw["net_id"]) != wire.net:
            raise ValueError(f"WIRE_NET_MISMATCH {member.pointer}")
        left, right = raw["from"], raw["to"]
        endpoints[member.pointer + "/from"] = left
        endpoints[member.pointer + "/to"] = right
        graph[left].append(right)
        graph[right].append(left)
    a = required(endpoints, row.expect.a, "wire.a")
    b = required(endpoints, row.expect.b, "wire.b")
    seen, queue = set(), [a]
    while queue:
        node = queue.pop()
        if node not in seen:
            seen.add(node)
            queue.extend(graph[node])
    if (
        seen != graph.keys()
        or a == b
        or any(
            len(neighbors) != (1 if node in (a, b) else 2)
            for node, neighbors in graph.items()
        )
    ):
        raise ValueError(f"INVALID_FRAGMENT_CHAIN {row.pointer}")
    if {lookup["ports"].get(a), lookup["ports"].get(b)} != {wire.a, wire.b}:
        raise ValueError(f"WIRE_ENDPOINT_MISMATCH {row.pointer}")
    original = data[row.pointer]
    for member in members:
        raw = data[member.pointer]
        if any(
            key in raw for key in ("physical_from", "physical_to", "physical_wire_id")
        ):
            if (
                raw.get("physical_from"),
                raw.get("physical_to"),
                raw.get("physical_wire_id"),
            ) != (a, b, original.get("id")):
                raise ValueError(f"PHYSICAL_SEGMENT_MISMATCH {member.pointer}")
    for interior in seen - {a, b}:
        if interior in lookup["report_links"] and lookup["report_links"][
            interior
        ] != original.get("id"):
            raise ValueError(f"REPORT_LINK_MISMATCH {interior}")
    bridge = original.get("connection_kind") == "TERMINAL_BRIDGE"
    if wire.medium != "conductor" or (
        wire.number is not None if bridge else original.get("number") != wire.number
    ):
        raise ValueError(f"WIRE_IDENTITY_MISMATCH {row.pointer}")
    return wire.id if bridge else None


def _pin(p, row, obj, lookup):
    exp = row.expect
    key = _key(row.pointer)
    if not isinstance(obj, dict) or exp.binding.rpartition("/")[0] != row.pointer:
        raise ValueError(f"PIN_POINTER_MISMATCH {row.pointer}")
    proof = obj.get(_key(exp.binding))
    src = required(p["sources"], exp.source, "pin.source")
    if not isinstance(proof, dict) or not (
        src.kind == "manufacturer"
        and proof.get("sha256") == src.document_sha256
        and proof.get("authority") == "MANUFACTURER_DOCUMENT"
        and proof.get("status") == "VERIFIED"
        and obj.get("pin_status", "VERIFIED") == "VERIFIED"
        and proof.get("target_port_id") == key
        and proof.get("target_device_id") == obj.get("device_id")
        and proof.get("supported_value") == obj.get("physical_pin")
        and obj.get("physical_pin")
        and proof.get("locator")
    ):
        raise ValueError(f"PIN_BINDING_MISMATCH {row.pointer}")
    owner = required(lookup["devices"], obj["device_id"], "pin.device")
    device = p["devices"][owner]
    expected = " ".join(value for value in (device.manufacturer, device.model) if value)
    if (
        not device.model
        or not proof.get("device_model")
        or proof["device_model"] != expected
        or (
            obj["device_id"] in lookup["models"]
            and proof["device_model"] != lookup["models"][obj["device_id"]]
        )
    ):
        raise ValueError(f"PIN_DEVICE_MODEL_MISMATCH {row.pointer}")
    port_id = _target(row, "ports") if row.target else exp.port
    if exp.open != (port_id is None) or (exp.port and exp.port != port_id):
        raise ValueError(f"PIN_OPEN_CONFLICT {row.pointer}")
    if port_id:
        port = required(p["ports"], port_id, "pin.port")
        if port.device != owner or (port.physical_pin, port.pin_source) != (
            obj["physical_pin"],
            exp.source,
        ):
            if not (
                row.disposition == "unresolved"
                and port.device == owner
                and port.physical_pin is None
            ):
                raise ValueError(f"PIN_TARGET_MISMATCH {row.pointer}")
    return PinBinding(
        pointer=row.pointer,
        device=owner,
        port=port_id,
        source_port=key,
        pin=obj["physical_pin"],
        source=src.id,
        document_sha256=src.document_sha256,
        locator=proof["locator"],
        open=exp.open,
    )


def compare(project, spec, data, source):
    p = {
        name: index(project, name)
        for name in ("sources", "ports", "devices", "wires", "nets")
    }
    lookup = defaultdict(dict)
    if spec.document_source:
        declared = required(
            p["sources"], spec.document_source, "mapping.document_source"
        )
        if declared.document_sha256 != spec.source_sha256:
            raise ValueError("SOURCE_DOCUMENT_DIGEST_MISMATCH")
    for link in (
        source.get("report_links", [])
        if isinstance(source.get("report_links"), list)
        else ()
    ):
        if isinstance(link, dict) and isinstance(link.get("port_id"), str):
            key = link["port_id"]
            if key in lookup["report_links"]:
                raise ValueError("DUPLICATE_REPORT_LINK")
            lookup["report_links"][key] = link.get("physical_wire_id")
    groups = defaultdict(list)
    for row in spec.rows:
        obj = data[row.pointer]
        if row.target:
            table = row.target.split("/")[1]
            if table in {"ports", "nets", "devices"}:
                source_id = (
                    obj.get("id", _key(row.pointer))
                    if isinstance(obj, dict)
                    else _key(row.pointer)
                )
                if not isinstance(source_id, str) or source_id in lookup[table]:
                    raise ValueError(f"SOURCE_ID_COLLISION {row.pointer}")
                lookup[table][source_id] = _target(row, table)
                if (
                    table == "devices"
                    and isinstance(obj, dict)
                    and obj.get("manufacturer_model")
                ):
                    lookup["models"][source_id] = obj["manufacturer_model"]
            groups[row.target].append(row)
        elif isinstance(row.expect, PinExpectation) and row.expect.port:
            lookup["ports"][_key(row.pointer)] = row.expect.port
    pins, proposals, bridges = [], [], []
    net_intents = []
    connected_nets = {
        obj["net_id"]
        for obj in data.values()
        if isinstance(obj, dict)
        and isinstance(obj.get("net_id"), str)
        and "from" in obj
        and "to" in obj
    }
    checked = set()
    for row in spec.rows:
        obj = data[row.pointer]
        if row.expect is None:
            continue
        if isinstance(row.expect, WireExpectation):
            if row.disposition != "mapped":
                raise ValueError("EXPECTED_PRIMARY_CONDUCTOR")
            bridge = _wire(p, row, groups[row.target], data, lookup)
            if bridge:
                bridges.append(bridge)
            checked.update(r.pointer for r in groups[row.target])
        elif isinstance(row.expect, PinExpectation):
            if row.disposition not in {"mapped", "unresolved"}:
                raise ValueError("EXPECTED_PIN_DECLARATION")
            if row.expect.source in spec.source_classes:
                raise ValueError("DERIVED_PIN_SOURCE")
            pins.append(_pin(p, row, obj, lookup))
        elif isinstance(row.expect, NetExpectation):
            key = _key(row.pointer)
            if (
                row.disposition != "archived"
                or not isinstance(obj, dict)
                or key in connected_nets
            ):
                raise ValueError(f"EXPECTED_UNCONNECTED_NET {row.pointer}")
            net_intents.append(
                NetIntent(
                    id=key,
                    pointer=row.pointer,
                    ports=obj.get("ports", []),
                    potential=obj.get("potential"),
                    role=obj.get("potential_role"),
                    status=obj.get("status"),
                )
            )
        else:
            if row.disposition != "proposed" or not isinstance(obj, dict):
                raise ValueError("EXPECTED_INTERFACE_PROPOSAL")
            proposal = ProposedInterface(
                id=obj.get("id"),
                protocol=row.expect.protocol,
                a=obj.get("from"),
                b=obj.get("to"),
                net=obj.get("net_id"),
                pointer=row.pointer,
            )
            if proposal.id in p["wires"] or proposal.a == proposal.b:
                raise ValueError(f"PROPOSED_INTERFACE_CONFLICT {proposal.id}")
            ports = source.get("ports")
            nets = source.get("nets")
            if (
                not isinstance(ports, dict)
                or not isinstance(nets, dict)
                or proposal.a not in ports
                or proposal.b not in ports
            ):
                raise ValueError(f"PROPOSED_ENDPOINT_MISSING {proposal.id}")
            net = nets.get(proposal.net)
            if not isinstance(net, dict) or not {proposal.a, proposal.b}.issubset(
                net.get("ports", [])
            ):
                raise ValueError(f"PROPOSED_NET_MISMATCH {proposal.id}")
            if "protocol" in obj and obj["protocol"] != proposal.protocol:
                raise ValueError("PROPOSED_PROTOCOL_MISMATCH")
            proposals.append(proposal)
        checked.add(row.pointer)
    unique((pin.port for pin in pins if pin.port), "pin binding")
    unique(((pin.device, pin.pin) for pin in pins), "declared pin")
    unique((link.id for link in proposals), "proposed link")
    unique((net.id for net in net_intents), "source net")
    unique((cap.port for cap in spec.capacities), "port capacity")
    for limit in spec.capacities:
        required(p["ports"], limit.port, "capacity.port")
        if (
            required(p["sources"], limit.source, "capacity.source").kind
            != "manufacturer"
            or limit.source in spec.source_classes
        ):
            raise ValueError("CAPACITY_SOURCE_REQUIRED")
    return ImportedFacts(
        pins=pins,
        proposals=proposals,
        bridges=bridges,
        capacities=spec.capacities,
        net_intents=net_intents,
        source_classes=spec.source_classes,
        requirements=spec.requirements,
    ), checked
