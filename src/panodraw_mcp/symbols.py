"""Versioned schematic symbol data and source-bound project selections."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from functools import cache
from math import cos, dist, radians, sin
from pathlib import Path
from typing import Annotated, Literal

from packaging.licenses import InvalidLicenseExpression, canonicalize_license_expression
from pydantic import Field, field_validator, model_validator

from .mechanisms import by_path
from .model import Digest, Key, Project, Record, Role, Text, index

Scalar = Annotated[float, Field(allow_inf_nan=False, ge=-200, le=200)]
Radius = Annotated[float, Field(allow_inf_nan=False, gt=0, le=100)]
Angle = Annotated[float, Field(allow_inf_nan=False, ge=0, lt=360)]
Sweep = Annotated[float, Field(allow_inf_nan=False, gt=0, lt=360)]
Point = tuple[Scalar, Scalar]
Rotation = Literal[0, 90, 180, 270]
Pen = Literal["symbol", "mechanical"]
PathKind = Literal["normally_open", "normally_closed", "breaker", "coil"]

STANDARD_REFERENCE = "https://webstore.iec.ch/en/publication/2723"


class Line(Record):
    kind: Literal["line"] = "line"
    a: Point
    b: Point
    pen: Pen = "symbol"

    @model_validator(mode="after")
    def nonzero(self):
        if self.a == self.b:
            raise ValueError("ZERO_LENGTH_SYMBOL_LINE")
        return self


class Polyline(Record):
    kind: Literal["polyline"] = "polyline"
    points: Annotated[tuple[Point, ...], Field(min_length=2, max_length=72)]
    closed: bool = False
    pen: Pen = "symbol"

    @model_validator(mode="after")
    def nonzero(self):
        if self.closed and len(set(self.points)) < 3:
            raise ValueError("DEGENERATE_SYMBOL_POLYGON")
        if len(self.points) != len(set(self.points)):
            raise ValueError("DUPLICATE_SYMBOL_VERTEX")
        return self


class Circle(Record):
    kind: Literal["circle"] = "circle"
    center: Point
    radius: Radius
    pen: Pen = "symbol"


class Arc(Record):
    kind: Literal["arc"] = "arc"
    center: Point
    radius: Radius
    start: Angle
    sweep: Sweep
    pen: Pen = "symbol"


Primitive = Annotated[Line | Polyline | Circle | Arc, Field(discriminator="kind")]


@dataclass(frozen=True)
class Shape:
    """Placed geometry in millimetres, without model electrical connectivity."""

    origin: tuple[float, float]
    parts: tuple[Line | Polyline | Circle | Arc, ...]
    rotation: Rotation = 0
    scale: float = 1.0
    symbol: str = ""
    identity: str = ""
    role: str = ""

    def xy(self, point):
        x, y = point
        x, y = ((x, y), (-y, x), (-x, -y), (y, -x))[self.rotation // 90]
        return self.origin[0] + x * self.scale, self.origin[1] + y * self.scale

    def bounds_for_layout(self):
        for part in self.parts:
            if isinstance(part, Line):
                yield self.xy(part.a), self.xy(part.b)
            elif isinstance(part, Polyline):
                points = part.points
                if part.closed:
                    points += points[:1]
                yield from zip(
                    map(self.xy, points), map(self.xy, points[1:]), strict=False
                )
            else:
                start, sweep = (
                    (part.start, part.sweep) if isinstance(part, Arc) else (0, 360)
                )
                count = max(1, round(sweep / 10))
                points = []
                for step in range(count + 1):
                    a = radians(start + sweep * step / count)
                    cx, cy = part.center
                    points.append(
                        self.xy((cx + part.radius * cos(a), cy + part.radius * sin(a)))
                    )
                yield from zip(points, points[1:], strict=False)


class SymbolPin(Record):
    id: Key
    at: Point
    roles: Annotated[tuple[Role, ...], Field(min_length=1)]


class Symbol(Record):
    id: Key
    family: Key
    title: Text
    references: tuple[Text, ...] = ()
    device_kinds: tuple[Key, ...] = ()
    path_kinds: tuple[PathKind, ...] = ()
    shared_operator: bool = False
    pins: Annotated[tuple[SymbolPin, ...], Field(max_length=24)] = ()
    geometry: Annotated[tuple[Primitive, ...], Field(min_length=1, max_length=96)]
    operator: Annotated[tuple[Primitive, ...], Field(max_length=32)] = ()

    @model_validator(mode="after")
    def anchors(self):
        if self.shared_operator and not self.path_kinds:
            raise ValueError("SYMBOL_SHARED_OPERATOR_NEEDS_PATH_KIND")
        if len(self.pins) != len({p.id for p in self.pins}):
            raise ValueError("DUPLICATE_SYMBOL_PIN")
        if len(self.pins) != len({p.at for p in self.pins}):
            raise ValueError("COINCIDENT_SYMBOL_PINS")
        ends = set()
        for part in self.geometry:
            if isinstance(part, Line):
                ends.update((part.a, part.b))
            elif isinstance(part, Polyline):
                ends.update((part.points[0], part.points[-1]))
        if any(p.at not in ends for p in self.pins):
            raise ValueError("SYMBOL_PIN_WITHOUT_GEOMETRY")
        if self.path_kinds and (
            self.device_kinds
            or [p.id for p in self.pins] != ["a", "b"]
            or self.pins[0].at[1] != self.pins[1].at[1]
            or self.pins[0].at[0] >= self.pins[1].at[0]
        ):
            raise ValueError("DEVICE_PATH_SYMBOL_ANCHORS")
        return self

    def placed(
        self,
        x,
        y,
        *,
        rotation=0,
        scale=1.0,
        identity="",
        role="",
        include_operator=True,
    ):
        parts = self.geometry + (self.operator if include_operator else ())
        return Shape((x, y), parts, rotation, scale, self.id, identity, role)


class SymbolLibrary(Record):
    schema_version: Literal["panodraw.symbols/v1"] = "panodraw.symbols/v1"
    id: Key
    release: Annotated[str, Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$", max_length=24)]
    author: Text
    license: Text
    reference: Text
    symbols: Annotated[tuple[Symbol, ...], Field(min_length=1)]

    @field_validator("license")
    @classmethod
    def spdx_license(cls, value: str) -> str:
        try:
            canonicalize_license_expression(value)
        except InvalidLicenseExpression as e:
            raise ValueError("SYMBOL_LIBRARY_INVALID_SPDX_EXPRESSION") from e
        # Validation preserves the declaration's spelling and its revision digest.
        return value

    @model_validator(mode="after")
    def identities(self):
        if len(self.symbols) != len({s.id for s in self.symbols}):
            raise ValueError("DUPLICATE_SYMBOL_ID")
        return self

    def digest(self):
        return hashlib.sha256(
            json.dumps(
                self.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
            ).encode()
        ).hexdigest()


class SymbolBinding(Record):
    target: Literal["device", "path"]
    id: Key
    symbol: Key
    source: Key
    ports: dict[Key, Key] = Field(default_factory=dict)


class SymbolSelections(Record):
    external: SymbolLibrary | None = None
    external_sha256: Digest | None = None
    bindings: tuple[SymbolBinding, ...] = ()

    @model_validator(mode="after")
    def locked(self):
        if (self.external.digest() if self.external else None) != self.external_sha256:
            raise ValueError("SYMBOL_LIBRARY_HASH_MISMATCH")
        ids = {(b.target, b.id) for b in self.bindings}
        if len(ids) != len(self.bindings):
            raise ValueError("DUPLICATE_SYMBOL_BINDING")
        return self


@cache
def builtin_library() -> SymbolLibrary:
    return SymbolLibrary.model_validate_json(
        Path(__file__).with_name("technical-symbols.json").read_bytes()
    )


@cache
def builtin_symbols() -> dict[str, Symbol]:
    return {s.id: s for s in builtin_library().symbols}


@cache
def path_variants() -> dict[str, Symbol]:
    """Typed path views of device artwork, without reserving new catalog IDs."""
    device = builtin_symbols()["solenoid"]
    winding = Symbol.model_validate(
        {
            **device.model_dump(),
            "device_kinds": (),
            "path_kinds": ("coil",),
            "pins": tuple(
                dict(
                    id=pin.id,
                    at=pin.at,
                    roles=tuple(
                        role for role in pin.roles if role not in {"pe", "data"}
                    ),
                )
                for pin in device.pins
            ),
        }
    )
    return {winding.id: winding}


@dataclass(frozen=True)
class DeviceGlyph:
    symbol: Symbol
    ports: dict[str, str]
    role: str
    channel_roles: tuple[tuple[str, str], ...] = ()


class Symbols:
    def __init__(self, project: Project):
        self.project = project
        self.mechanisms = by_path(project)
        self._owners = index(project, "devices")
        self._ports = index(project, "ports")
        self.definitions = dict(builtin_symbols())
        selected = getattr(project, "symbols", None)
        self.bindings = {}
        if selected:
            self.bindings = {(b.target, b.id): b for b in selected.bindings}
            if selected.external:
                for symbol in selected.external.symbols:
                    if symbol.id in self.definitions:
                        raise ValueError(f"BUILTIN_SYMBOL_OVERRIDE {symbol.id}")
                    self.definitions[symbol.id] = symbol

    def _selection(self, binding):
        if binding.target == "path" and binding.symbol in path_variants():
            return path_variants()[binding.symbol]
        return self.definitions.get(binding.symbol)

    def validate(self):
        devices, paths, ports, sources = (
            index(self.project, n)
            for n in ("devices", "device_paths", "ports", "sources")
        )
        for (target, key), binding in self.bindings.items():
            symbol = self._selection(binding)
            if symbol is None or binding.source not in sources:
                raise ValueError(f"SYMBOL_BINDING_NO_SOURCE_OR_DEFINITION {key}")
            if sources[binding.source].kind == "calculator":
                raise ValueError(f"SYMBOL_BINDING_NEEDS_DEVICE_EVIDENCE {key}")
            pins = {pin.id: pin for pin in symbol.pins}
            if target == "path":
                path = paths.get(key)
                if not path or path.kind not in symbol.path_kinds:
                    raise ValueError(f"SYMBOL_PATH_KIND_MISMATCH {key}")
                if binding.ports != {"a": path.a, "b": path.b}:
                    raise ValueError(f"SYMBOL_PATH_ENDPOINT_MISMATCH {key}")
                owner = ports[path.a].device
                if (
                    key in self.mechanisms
                    or symbol.id in path_variants()
                    or symbol.id == "solenoid-valve"
                ):
                    expected = self._default_path(path)
                    if symbol.id != expected.id and (
                        symbol.id in builtin_symbols() or symbol.family != expected.id
                    ):
                        raise ValueError(f"SYMBOL_MECHANISM_MISMATCH {key}")
            else:
                device = devices.get(key)
                if not device or device.kind not in symbol.device_kinds:
                    raise ValueError(f"SYMBOL_DEVICE_KIND_MISMATCH {key}")
                owner = device.id
            if set(binding.ports) != set(pins) or len(
                set(binding.ports.values())
            ) != len(binding.ports):
                raise ValueError(f"SYMBOL_PIN_MAP_MISMATCH {key}")
            for name, port in binding.ports.items():
                if port not in ports or ports[port].device != owner:
                    raise ValueError(f"SYMBOL_PORT_OWNERSHIP {key} {port}")
                if ports[port].role not in pins[name].roles:
                    raise ValueError(f"SYMBOL_PORT_ROLE {key} {port}")
            if target == "device" and devices[owner].kind in {"plc", "motor"}:
                self.device_glyphs(owner)

    def path(self, path) -> Symbol:
        binding = self.bindings.get(("path", path.id))
        if binding:
            symbol = self._selection(binding)
            if symbol is None:
                raise ValueError(f"SYMBOL_BINDING_NO_SOURCE_OR_DEFINITION {path.id}")
            return symbol
        return self._default_path(path)

    def _default_path(self, path):
        device = self._owners[self._ports[path.a].device]
        operator = self.mechanisms.get(path.id)
        if operator:
            kind = operator.kind
            if path.kind == "breaker":
                return self.definitions[
                    {
                        "breaker": "circuit-breaker",
                        "motor_protection": "motor-protection",
                        "thermal": "thermal-overload",
                        "fuse": "fuse",
                    }[kind]
                ]
            if kind == "solenoid":
                return path_variants()["solenoid"]
            if kind == "solenoid_valve":
                return self.definitions["solenoid-valve"]
            if kind == "thermal" and path.kind == "normally_closed":
                return self.definitions["thermal-nc"]
            if path.id in operator.main:
                no = path.kind == "normally_open"
                if kind == "pushbutton":
                    return self.definitions["pushbutton" if no else "pushbutton-nc"]
                if kind == "emergency_stop":
                    return self.definitions["emergency-no" if no else "emergency-stop"]
                if kind == "rotary" and no:
                    return self.definitions["rotary-disconnector"]
        if (
            path.kind == "normally_open"
            and device.kind == "contactor"
            and (not operator or path.id in operator.main)
        ):
            return self.definitions["contactor"]
        return self.definitions[
            {
                "normally_open": "no-contact",
                "normally_closed": "nc-contact",
                "breaker": "protection-unresolved",
                "coil": "relay-coil",
            }[path.kind]
        ]

    def device_glyphs(self, owner_id: str) -> list[DeviceGlyph]:
        """One grouped motor or the actual PLC channels, with explicit port ownership."""
        device = self._owners[owner_id]
        binding = self.bindings.get(("device", owner_id))
        if binding:
            symbol = self.definitions[binding.symbol]
            if device.kind == "motor" and set(binding.ports.values()) != {
                p.id
                for p in self._ports.values()
                if p.device == owner_id
                and p.role in {"line", "neutral", "pe", "positive", "return"}
            }:
                raise ValueError(f"INCOMPLETE_MOTOR_SYMBOL {owner_id}")
            if device.kind == "plc":
                roles = tuple(
                    sorted(
                        (ch.port, ch.direction)
                        for ch in self.project.channels
                        if self._ports[ch.port].device == owner_id and not ch.spare
                    )
                )
                if not roles or not {port for port, _ in roles} <= set(
                    binding.ports.values()
                ):
                    raise ValueError(f"INCOMPLETE_PLC_SYMBOL {owner_id}")
                return [
                    DeviceGlyph(
                        symbol,
                        binding.ports,
                        roles[0][1] if len(roles) == 1 else "plc",
                        roles,
                    )
                ]
            return [DeviceGlyph(symbol, binding.ports, device.kind)]
        if device.kind == "plc":
            return [
                DeviceGlyph(
                    self.definitions["plc-point"],
                    {"io": ch.port},
                    ch.direction,
                    ((ch.port, ch.direction),),
                )
                for ch in sorted(self.project.channels, key=lambda c: c.id)
                if self._ports[ch.port].device == owner_id and not ch.spare
            ]
        if device.kind != "motor":
            raise ValueError(f"DEVICE_GLYPH_UNRESOLVED {owner_id}")
        ports = [p for p in self._ports.values() if p.device == owner_id]
        coupling = getattr(self.project, "coupling", None)
        phases = {a.port: a.phase for a in coupling.assignments} if coupling else {}
        lines = sorted(
            (p.id for p in ports if p.role == "line"),
            key=lambda k: (phases.get(k, ""), k),
        )
        n = device.phase_count
        neutral = [p.id for p in ports if p.role == "neutral"]
        earth = [p.id for p in ports if p.role == "pe"]
        if (
            not n
            or len(lines) != n
            or len(neutral) != (1 if n == 1 else 0)
            or len(earth) > 1
            or any(p.role in {"positive", "return"} for p in ports)
        ):
            raise ValueError(f"MOTOR_GLYPH_TOPOLOGY_UNRESOLVED {owner_id}")
        name = f"motor-{n}ph" + ("-pe" if earth else "")
        anchors = {f"p{i}": k for i, k in enumerate(lines + neutral, 1)}
        if earth:
            anchors["earth"] = earth[0]
        return [DeviceGlyph(self.definitions[name], anchors, device.kind)]


def align_device(symbol, positions, identity, role):
    """Bind every declared attachment to a placed model port."""
    if not symbol.pins:
        raise ValueError(f"SYMBOL_LAYOUT_REQUIRES_DEVICE_ANCHORS {identity}")
    origin_pin = symbol.pins[0]
    x, y = positions[origin_pin.id]
    scale = 1.0
    if len(symbol.pins) > 1:
        next_pin = symbol.pins[1]
        scale = dist((x, y), positions[next_pin.id]) / dist(origin_pin.at, next_pin.at)
    if not scale:
        raise ValueError(f"SYMBOL_DEVICE_LAYOUT_COLLAPSED {identity}")
    for angle in (0, 90, 180, 270):
        dx, dy = symbol.placed(0, 0, rotation=angle, scale=scale).xy(origin_pin.at)
        placed = symbol.placed(
            x - dx, y - dy, rotation=angle, scale=scale, identity=identity, role=role
        )
        if all(
            dist(placed.xy(pin.at), positions[pin.id]) < 0.015 for pin in symbol.pins
        ):
            return placed
    raise ValueError(f"SYMBOL_DEVICE_LAYOUT_DOES_NOT_MATCH_PINS {identity}")


def across(symbol, a, b, identity="", role="", *, include_operator=True):
    """Place a fixed-size body between anchors, extending only its straight leads."""
    (x, y), (u, v) = a, b
    if x == u:
        rotation = 90 if v > y else 270
    elif y == v:
        rotation = 0 if u > x else 180
    else:
        raise ValueError("SYMBOL_ANCHORS_NEED_ORTHOGONAL_AXIS")
    first, second = symbol.pins
    available = max(abs(u - x), abs(v - y))
    span = second.at[0] - first.at[0]
    if available < span - 1e-6:
        raise ValueError(f"SYMBOL_REQUIRES_PORT_SPACING {symbol.id}")
    pad = max(0.0, (available - span) / 2)
    left, right = first.at, second.at
    ends = left[0] - pad, right[0] + pad
    frozen = symbol.placed(0, 0, rotation=rotation)
    dx, dy = frozen.xy((ends[0], left[1]))
    leads = (
        (
            Line(a=(ends[0], left[1]), b=left),
            Line(a=right, b=(ends[1], right[1])),
        )
        if pad > 1e-6
        else ()
    )
    parts = symbol.geometry + (symbol.operator if include_operator else ())
    return Shape(
        (x - dx, y - dy),
        parts + leads,
        rotation,
        symbol=symbol.id,
        identity=identity,
        role=role,
    )
