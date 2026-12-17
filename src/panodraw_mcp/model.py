"""The electrical document. Machine identities are separate from printed tags."""

from __future__ import annotations

from collections import Counter
from datetime import date
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    StringConstraints,
    model_validator,
)

Key = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")]
Text = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=160,
        pattern=r"^[^\x00-\x1f\x7f]+$",
    ),
]
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
Number = Annotated[str, StringConstraints(pattern=r"^[0-9]+$")]
Direction = Literal["DI", "DO", "AI", "AO"]
Role = Literal["signal", "line", "neutral", "pe", "positive", "return", "data"]
Voltage = Annotated[float, Field(ge=0, allow_inf_nan=False)]
CurrentType = Literal["ac", "dc"]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Source(Record):
    id: Key
    kind: Literal["user_decision", "manufacturer", "calculator", "synthetic"]
    title: Text
    reference: Text
    document_sha256: Digest | None = None


class Requirement(Record):
    id: Key
    description: Text
    source: Key
    input_needed: Text | None = None


class Device(Record):
    id: Key
    tag: Text
    kind: Literal[
        "supply",
        "dc_supply",
        "protection",
        "contactor",
        "relay",
        "motor",
        "drive",
        "plc",
        "sensor",
        "switch",
        "load",
        "heater",
        "terminal",
        "network",
        "boundary",
        "custom",
    ]
    enclosure: Key
    source: Key
    description: Text | None = None
    manufacturer: Text | None = None
    model: Text | None = None
    part_source: Key | None = None
    service_state: Literal["active", "unused"] = "active"
    phase_count: Literal[1, 3] | None = None


class DevicePath(Record):
    id: Key
    a: Key
    b: Key
    kind: Literal["breaker", "normally_open", "normally_closed", "coil"]
    source: Key


Interface = Literal[
    "ethernet",
    "ethercat_in",
    "ethercat_out",
    "rs485_d1",
    "rs485_d0",
    "rs485_common",
    "feedback_drive",
    "feedback_motor",
]


class Port(Record):
    id: Key
    device: Key
    label: Text
    role: Role = "signal"
    interface: Interface | None = None
    source: Key
    physical_pin: Text | None = None
    pin_source: Key | None = None
    voltage_v: Voltage | None = None
    current_type: CurrentType | None = None
    pe_origin: bool = False


class Potential(Record):
    id: Key
    label: Text
    role: Role
    source: Key
    voltage_v: Voltage | None = None
    current_type: CurrentType | None = None
    phase: Key | None = None


class Net(Record):
    id: Key
    potential: Key
    source: Key
    label: Text | None = None


class Function(Record):
    id: Key
    family: Key
    title: Text
    source: Key


class Strip(Record):
    id: Key
    tag: Text
    enclosure: Key
    source: Key


class Terminal(Record):
    id: Key
    strip: Key
    position: Text
    inner: Key
    outer: Key
    source: Key


class Cable(Record):
    id: Key
    tag: Text
    source: Key


class Core(Record):
    id: Key
    cable: Key
    label: Text
    source: Key
    spare: bool = False


class NetworkSegment(Record):
    id: Key
    protocol: Literal["ethernet", "ethercat", "rs485", "motor_feedback"]
    cable: Key
    function: Key
    wires: Annotated[list[Key], Field(min_length=1, max_length=3)]
    source: Key


class Wire(Record):
    id: Key
    net: Key
    function: Key
    a: Key
    b: Key
    source: Key
    medium: Literal["conductor", "cable_link"] = "conductor"
    number: Number | None = None
    cable: Key | None = None
    core: Key | None = None


class Channel(Record):
    id: Key
    port: Key
    direction: Direction
    name: Text
    source: Key
    terminal: Key | None = None
    address: Text | None = None
    address_source: Key | None = Field(
        default=None,
        description=(
            "An address requires a user_decision or manufacturer source ID in v2. "
            "Omit both address and address_source if there is no such evidence."
        ),
    )
    spare: bool = False


class DrivePhase(Record):
    source_port: Key
    inlet_terminal: Key
    poles: list[Key]
    drive_input: Key
    drive_output: Key
    field_terminal: Key
    motor_port: Key


class DriveEarth(Record):
    source_port: Key
    inlet_terminal: Key
    bond: Key
    drive_port: Key
    field_terminal: Key
    motor_port: Key


class DriveDiagram(Record):
    kind: Literal["drive_power"]
    id: Key
    title: Text
    source: Key
    phases: Annotated[list[DrivePhase], Field(min_length=3, max_length=3)]
    earth: DriveEarth


class HeatingDiagram(Record):
    kind: Literal["transformer_heating"]
    id: Key
    title: Text
    source: Key
    line: Key
    neutral: Key
    breaker: Key
    contact: Key
    open_contact: Key | None = None
    coil: Key
    coil_supply: Key
    coil_return: Key
    primary: Annotated[list[Key], Field(min_length=2, max_length=2)]
    secondary: Annotated[list[Key], Field(min_length=2, max_length=2)]
    unused_secondary_end: Key | None = None
    earth: Key
    earth_source: Key
    field_terminals: Annotated[list[Key], Field(min_length=2, max_length=2)]
    load: Annotated[list[Key], Field(min_length=2, max_length=2)]


class RelayCircuit(Record):
    coil: Key
    contact: Key
    unused_contact: Key | None = None
    channel: Key
    common: Key | None = None
    feed: Key
    outlet: Key
    load_kind: Literal["solenoid", "solenoid_valve", "lamp"] | None = None
    load_ports: Annotated[list[Key], Field(min_length=2, max_length=2)] | None = None
    return_terminal: Key | None = None
    return_source: Key | None = None


class RelayDiagram(Record):
    kind: Literal["relay_outputs"]
    id: Key
    title: Text
    source: Key
    circuits: Annotated[list[RelayCircuit], Field(min_length=1)]


class FieldSupply(Record):
    port: Key
    terminal: Key
    feed: Key


class FieldCircuit(Record):
    channel: Key
    signal_terminal: Key
    device_kind: Literal[
        "pnp_no", "pulse_sensor", "sensor", "pushbutton", "stop_contact", "open"
    ]
    signal: Key | None = None
    supply: FieldSupply | None = None
    return_supply: FieldSupply | None = None


class FieldDiagram(Record):
    kind: Literal["field_inputs"]
    id: Key
    title: Text
    source: Key
    circuits: Annotated[list[FieldCircuit], Field(min_length=1)]


class PairDiagram(Record):
    kind: Literal["device_pair"]
    id: Key
    title: Text
    source: Key
    left_ports: Annotated[list[Key], Field(min_length=2, max_length=2)]
    right_ports: Annotated[list[Key], Field(min_length=2, max_length=2)]
    right_kind: Literal["network", "resistor"]
    rating: Text | None = None
    terminals: Annotated[list[Key], Field(min_length=2, max_length=2)] | None = None


class DistributionDiagram(Record):
    kind: Literal["terminal_distribution"]
    id: Key
    title: Text
    source: Key
    chains: Annotated[list[list[Key]], Field(min_length=1, max_length=4)]
    crosslinks: list[Annotated[list[Key], Field(min_length=2, max_length=2)]] = Field(
        default_factory=list
    )


class SupplyDiagram(Record):
    kind: Literal["dc_supply"]
    id: Key
    title: Text
    source: Key
    breaker: Key
    feed: Key
    neutral_feed: Key
    line_upstream: Key | None = None
    neutral_upstream: Key | None = None
    earth_feed: Key
    line: Key
    neutral: Key
    earth: Key
    positive: Key
    return_port: Key
    positive_terminal: Key
    return_terminal: Key


class DCPort(Record):
    port: Key
    feed: Key
    designation: Text | None = None


class DCConsumers(Record):
    kind: Literal["dc_consumers"]
    id: Key
    title: Text
    source: Key
    groups: Annotated[list[list[DCPort]], Field(min_length=1, max_length=3)]


Diagram = Annotated[
    DriveDiagram
    | HeatingDiagram
    | RelayDiagram
    | FieldDiagram
    | PairDiagram
    | DistributionDiagram
    | SupplyDiagram
    | DCConsumers,
    Field(discriminator="kind"),
]


class DrawingInfo(Record):
    installation: Text | None = None
    drawn_by: Text | None = None


class Profile(Record):
    paper: Literal["A0", "A1", "A2", "A3", "A4"] = "A3"

    @property
    def paper_mm(self) -> tuple[int, int]:
        return {
            "A0": (1189, 841),
            "A1": (841, 594),
            "A2": (594, 420),
            "A3": (420, 297),
            "A4": (297, 210),
        }[self.paper]

    language: Literal["en", "tr"] = "en"
    columns: Annotated[int, Field(ge=2, le=12)] = 8
    column_origin: Literal[0, 1] = 1
    require_functional_controls: bool = False
    drawing_info: DrawingInfo = Field(default_factory=DrawingInfo)


class Project(Record):
    # Derived only from an authenticated migration archive. Not a user field.
    _proposed_wires: frozenset[str] = PrivateAttr(default=frozenset())

    @property
    def proposed_wires(self) -> frozenset[str]:
        return self._proposed_wires

    schema_version: Literal["panodraw.project/v1"] = "panodraw.project/v1"
    id: Key
    title: Text
    document: Text
    profile: Profile = Field(default_factory=Profile)
    revision: Annotated[int, Field(ge=1)] = 1
    parent: Digest | None = None
    issue_date: date
    sources: list[Source] = Field(default_factory=list)
    requirements: list[Requirement] = Field(default_factory=list)
    devices: list[Device] = Field(default_factory=list)
    ports: list[Port] = Field(default_factory=list)
    device_paths: list[DevicePath] = Field(default_factory=list)
    potentials: list[Potential] = Field(default_factory=list)
    nets: list[Net] = Field(default_factory=list)
    functions: list[Function] = Field(default_factory=list)
    strips: list[Strip] = Field(default_factory=list)
    terminals: list[Terminal] = Field(default_factory=list)
    cables: list[Cable] = Field(default_factory=list)
    cores: list[Core] = Field(default_factory=list)
    wires: list[Wire] = Field(default_factory=list)
    network_segments: list[NetworkSegment] = Field(default_factory=list)
    channels: list[Channel] = Field(default_factory=list)
    diagrams: list[Diagram] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_references(self) -> Project:
        validate_graph(self)
        return self


RECORD_TYPES = {
    "sources": Source,
    "requirements": Requirement,
    "devices": Device,
    "ports": Port,
    "device_paths": DevicePath,
    "potentials": Potential,
    "nets": Net,
    "functions": Function,
    "strips": Strip,
    "terminals": Terminal,
    "cables": Cable,
    "cores": Core,
    "wires": Wire,
    "network_segments": NetworkSegment,
    "channels": Channel,
    "diagrams": Diagram,
}


def index(project: Project, name: str) -> dict:
    return {record.id: record for record in getattr(project, name)}


def unique(values, field: str) -> None:
    for value, count in Counter(values).items():
        if count > 1:
            raise ValueError(f"DUPLICATE {field} {value}")


def required(records: dict, key: str, subject: str):
    try:
        return records[key]
    except KeyError:
        raise ValueError(f"UNKNOWN_REFERENCE {subject} {key}") from None


def validate_graph(p: Project) -> None:
    tables = {name: index(p, name) for name in RECORD_TYPES}
    sources = tables["sources"]
    for name, table in tables.items():
        unique((x.id.casefold() for x in getattr(p, name)), f"{name}.id")
        if name != "sources":
            for x in table.values():
                required(sources, x.source, f"{name}/{x.id}.source")
    unique(
        ((d.enclosure.casefold(), d.tag.casefold()) for d in p.devices), "device tag"
    )
    unique(((s.enclosure.casefold(), s.tag.casefold()) for s in p.strips), "strip tag")
    unique(((t.strip, t.position.casefold()) for t in p.terminals), "terminal position")
    unique(((c.cable, c.label.casefold()) for c in p.cores), "core label")
    unique((c.tag.casefold() for c in p.cables), "cable tag")
    for core in p.cores:
        required(tables["cables"], core.cable, f"{core.id}.cable")
    unique((w.number for w in p.wires if w.number is not None), "wire number")
    unique((w.core for w in p.wires if w.core is not None), "assigned core")
    unique((c.port for c in p.channels), "channel port")
    for n in p.nets:
        required(tables["potentials"], n.potential, f"{n.id}.potential")
    for d in p.devices:
        if (d.model and not d.part_source) or (
            d.part_source and not (d.model or d.manufacturer)
        ):
            raise ValueError(f"PART_EVIDENCE_REQUIRED {d.id}")
        if d.part_source:
            check_legacy_binding(sources, d.part_source, d.id)
    for port in p.ports:
        required(tables["devices"], port.device, f"{port.id}.device")
        if port.interface and port.role != "data":
            raise ValueError(f"DATA_INTERFACE_ROLE_REQUIRED {port.id}")
        if bool(port.physical_pin) != bool(port.pin_source):
            raise ValueError(f"PIN_EVIDENCE_REQUIRED {port.id}")
        if port.pin_source:
            check_legacy_binding(sources, port.pin_source, port.id)
    unique(
        ((x.device, x.physical_pin.casefold()) for x in p.ports if x.physical_pin),
        "physical pin",
    )

    port_net = {}
    for wire in p.wires:
        net = required(tables["nets"], wire.net, f"{wire.id}.net")
        potential = tables["potentials"][net.potential]
        required(tables["functions"], wire.function, f"{wire.id}.function")
        if wire.medium == "cable_link" and (
            wire.core is not None
            or wire.number is not None
            or potential.role != "data"
            or wire.cable is None
        ):
            raise ValueError(f"INVALID_CABLE_LINK_METADATA {wire.id}")
        if wire.a == wire.b:
            raise ValueError(f"SELF_CONNECTION {wire.id}")
        if wire.cable:
            required(tables["cables"], wire.cable, f"{wire.id}.cable")
        if (
            wire.core
            and required(tables["cores"], wire.core, f"{wire.id}.core").cable
            != wire.cable
        ):
            raise ValueError(f"CORE_CABLE_MISMATCH {wire.id}")
        if wire.core and tables["cores"][wire.core].spare:
            raise ValueError(f"SPARE_CORE_ASSIGNED {wire.id}")
        for endpoint in (wire.a, wire.b):
            port = required(tables["ports"], endpoint, f"{wire.id}.port")
            prior = port_net.setdefault(endpoint, wire.net)
            if prior != wire.net:
                raise ValueError(f"MERGED_NETS {endpoint} {prior} {wire.net}")
            if port.role != "signal" or potential.role == "pe":
                if port.role != potential.role:
                    raise ValueError(f"POTENTIAL_ROLE_MISMATCH {wire.id} {endpoint}")

    unique((x for t in p.device_paths for x in (t.a, t.b)), "device path endpoint")
    for path in p.device_paths:
        a = required(tables["ports"], path.a, f"{path.id}.a")
        b = required(tables["ports"], path.b, f"{path.id}.b")
        owner = tables["devices"][a.device]
        allowed = {
            "breaker": {"protection"},
            "normally_open": {"switch", "contactor", "relay"},
            "normally_closed": {"switch", "contactor", "relay"},
            "coil": {"contactor", "relay", "load"},
        }
        if p.schema_version == "panodraw.project/v2":
            allowed["normally_open"].add("protection")
            allowed["normally_closed"].add("protection")
        if a.device != b.device or owner.kind not in allowed[path.kind]:
            raise ValueError(f"INVALID_DEVICE_PATH {path.id}")
        if a.id in port_net and port_net[a.id] == port_net.get(b.id):
            raise ValueError(f"DEVICE_PATH_BYPASSED {path.id}")
    unique((x for t in p.terminals for x in (t.inner, t.outer)), "terminal side")
    terminal_devices = []
    for t in p.terminals:
        strip = required(tables["strips"], t.strip, f"{t.id}.strip")
        inner = required(tables["ports"], t.inner, f"{t.id}.inner")
        outer = required(tables["ports"], t.outer, f"{t.id}.outer")
        device = tables["devices"][inner.device]
        if (
            inner.device != outer.device
            or device.kind != "terminal"
            or device.enclosure != strip.enclosure
        ):
            raise ValueError(f"INVALID_TERMINAL_OWNER {t.id}")
        if (
            inner.role != outer.role
            or port_net.get(t.inner)
            and port_net.get(t.outer)
            and port_net[t.inner] != port_net[t.outer]
        ):
            raise ValueError(f"TERMINAL_NET_MISMATCH {t.id}")
        terminal_devices.append(device.id)
    unique(terminal_devices, "terminal owner")
    for channel in p.channels:
        port = required(tables["ports"], channel.port, f"{channel.id}.port")
        if tables["devices"][port.device].kind != "plc":
            raise ValueError(f"INVALID_CHANNEL_OWNER {channel.id}")
        if channel.terminal:
            required(tables["terminals"], channel.terminal, f"{channel.id}.terminal")
        if bool(channel.address) != bool(channel.address_source):
            raise ValueError(f"ADDRESS_EVIDENCE_REQUIRED {channel.id}")
        if channel.address_source:
            required(sources, channel.address_source, f"{channel.id}.address_source")
    from .automation import validate_networks

    validate_networks(p, tables)
    unique(
        (
            (tables["ports"][c.port].device, c.address.casefold())
            for c in p.channels
            if c.address
        ),
        "channel address",
    )


def check_legacy_binding(sources: dict, key: str, subject: str) -> None:
    """Parse historical v1 records. New claims are checked in integrity.py."""
    source = required(sources, key, f"{subject}.evidence")
    if source.kind not in {"manufacturer", "synthetic"}:
        raise ValueError(f"MANUFACTURER_EVIDENCE_REQUIRED {subject}")
