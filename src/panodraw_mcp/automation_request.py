"""Source-bound additions to a multi-enclosure functional study (v2)."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from .model import Direction, Key, Record, Text, unique


class PortMap(Record):
    """An explicit selection of a documented configuration, never a PLC default."""

    profile: Key
    terminals: Key
    addresses: Key


class Station(Record):
    id: Key
    tag: Text
    enclosure: Key


class Controller(Station):
    supply_tag: Text
    control_v: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    input_common: Text
    output_common: Text
    profile: PortMap | None = None


class Conductor(Record):
    position: Text
    core: Text
    field_label: Text


class Landing(Record):
    id: Key
    title: Text
    field: Key
    strip_tag: Text
    cable_tag: Text


class FieldCircuit(Landing):
    plc: Key
    channel_label: Text
    address: Text | None = None
    address_source: Key | None = None
    direction: Direction
    kind: Literal["sensor", "actuator", "valve"]
    field_tag: Text
    signal: Conductor
    reference: Conductor
    positive: Conductor | None = None
    analog_common: Text | None = None

    @model_validator(mode="after")
    def shape(self):
        if (self.address is None) != (self.address_source is None):
            raise ValueError("ADDRESS_EVIDENCE_REQUIRED")
        if (self.direction in {"DI", "AI"}) != (self.kind == "sensor"):
            raise ValueError("FIELD_DIRECTION")
        if self.kind == "valve" and self.direction != "DO":
            raise ValueError("VALVE_REQUIRES_DO")
        if (self.direction in {"AI", "AO"}) != bool(self.analog_common):
            raise ValueError("ANALOG_REFERENCE_REQUIRED")
        if self.direction == "DI" and not self.positive:
            raise ValueError("SENSOR_SUPPLY_REQUIRED")
        if self.direction in {"DO", "AO"} and self.positive:
            raise ValueError("OUTPUT_SUPPLY_UNSUPPORTED")
        leads = [self.signal, self.reference] + (
            [self.positive] if self.positive else []
        )
        unique((lead.field_label.casefold() for lead in leads), "field endpoint")
        return self


class Feedback(Record):
    drive_label: Text
    motor_label: Text
    cable_tag: Text
    source: Key


class Phase(Conductor):
    inlet: Text
    outlet: Text


class Axis(Landing):
    kind: Literal["servo", "vfd"]
    enclosure: Key
    supply_tag: Text
    supply_v: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    protection: Literal["breaker", "fuse", "motor_protection"]
    protection_tag: Text
    drive_tag: Text
    motor_tag: Text
    three_phase: list[Phase] = Field(min_length=3, max_length=3)
    drive_earth: Text
    earth: Conductor
    feedback: Feedback | None = None

    @model_validator(mode="after")
    def shape(self):
        if (self.kind == "servo") != bool(self.feedback):
            raise ValueError("SERVO_FEEDBACK_REQUIRED_OR_FORBIDDEN")
        return self


class Connector(Record):
    device: Key
    label: Text
    interface: Literal["ethernet", "ethercat_out", "ethercat_in"]
    source: Key


class Link(Record):
    id: Key
    title: Text
    protocol: Literal["ethernet", "ethercat"]
    cable_tag: Text
    a: Connector
    b: Connector


class Automation(Record):
    version: Literal["automation/v1"]
    id: Key
    source: Key
    intent_id: Key | None = None
    controllers: list[Controller] = Field(default_factory=list)
    circuits: list[FieldCircuit] = Field(default_factory=list)
    axes: list[Axis] = Field(default_factory=list)
    nodes: list[Station] = Field(default_factory=list)
    links: list[Link] = Field(default_factory=list)

    @model_validator(mode="after")
    def distinct(self):
        members = [
            *self.controllers,
            *self.circuits,
            *self.axes,
            *self.nodes,
            *self.links,
        ]
        if not (self.controllers or self.circuits or self.axes or self.links):
            raise ValueError("EMPTY_AUTOMATION")
        unique((item.id.casefold() for item in members), "automation member")
        return self
