"""Source-declared mechanical coupling. Never infer coupling from a tag."""

from typing import Literal

from pydantic import Field

from .model import Key, Project, Record, Text, index, required, unique


class Mechanism(Record):
    id: Key
    device: Key
    kind: Literal[
        "coil",
        "solenoid",
        "solenoid_valve",
        "thermal",
        "breaker",
        "motor_protection",
        "fuse",
        "switch",
        "rotary",
        "pushbutton",
        "emergency_stop",
    ]
    source: Key
    coil: Key | None = None
    main: list[Key] = Field(default_factory=list)
    auxiliary: list[Key] = Field(default_factory=list)


class PhaseAssignment(Record):
    """An independent expected phase for one specific physical endpoint."""

    device: Key
    port: Key
    phase: Key
    source: Key
    pin: Text | None = None


class HoldingCircuit(Record):
    """Path IDs and supply endpoints for an expected start/stop function."""

    source: Key
    supply: Key
    common: Key
    start: Key
    stop: Key
    trip: Key
    hold: Key
    coil: Key


class Coupling(Record):
    holding: list[HoldingCircuit] = Field(default_factory=list)
    mechanisms: list[Mechanism] = Field(default_factory=list)
    assignments: list[PhaseAssignment] = Field(default_factory=list)

    def validate_for(self, project: Project):
        devices, paths, ports, sources = (
            index(project, name)
            for name in ("devices", "device_paths", "ports", "sources")
        )
        classes = project.imported.source_classes | project.declarations.source_classes

        def evidence(key, subject):
            source = required(sources, key, subject)
            if source.kind == "calculator" or classes.get(key) == "derived":
                raise ValueError(f"MECHANISM_EVIDENCE_REQUIRED {subject}")
            return source

        unique((c.coil for c in self.holding), "holding circuit")
        for circuit in self.holding:
            evidence(circuit.source, circuit.coil)
            required(ports, circuit.supply, "holding supply")
            required(ports, circuit.common, "holding return")
            for key in (
                circuit.coil,
                circuit.start,
                circuit.stop,
                circuit.hold,
                circuit.trip,
            ):
                required(paths, key, "holding circuit")
        unique((op.id.casefold() for op in self.mechanisms), "mechanism")
        unique((a.port for a in self.assignments), "phase assignment")
        used = set()
        contacts = {"normally_open", "normally_closed"}
        for op in self.mechanisms:
            owner = required(devices, op.device, op.id)
            evidence(op.source, op.id)
            protection = op.kind in {"thermal", "breaker", "motor_protection", "fuse"}
            allowed = (
                {"protection"}
                if protection
                else {"relay", "contactor", "load"}
                if op.kind == "coil"
                else {"switch"}
            )
            if op.kind in {"solenoid", "solenoid_valve"}:
                allowed = {"load"}
            if owner.kind not in allowed or owner.service_state != "active":
                raise ValueError(f"MECHANISM_OWNER {op.id}")
            if (op.kind in {"coil", "solenoid", "solenoid_valve"}) != bool(op.coil):
                raise ValueError(f"MECHANISM_COIL_REQUIRED_OR_FORBIDDEN {op.id}")
            if not (op.main or op.auxiliary or op.coil) or (protection and not op.main):
                raise ValueError(f"MECHANISM_PATH_REQUIRED {op.id}")
            if op.kind == "fuse" and op.auxiliary:
                raise ValueError(f"FUSE_AUXILIARY_UNSUPPORTED {op.id}")
            if owner.kind == "load" and (op.main or op.auxiliary):
                raise ValueError(f"LOAD_CONTACT_UNSUPPORTED {op.id}")
            for group, kinds in (
                (op.main, {"breaker"} if protection else contacts),
                (op.auxiliary, contacts),
                ([op.coil] if op.coil else [], {"coil"}),
            ):
                for key in group:
                    path = required(paths, key, op.id)
                    if key in used:
                        raise ValueError(f"MECHANISM_PATH_REUSED {key}")
                    used.add(key)
                    if ports[path.a].device != owner.id or path.kind not in kinds:
                        raise ValueError(f"MECHANISM_PATH_MISMATCH {op.id} {key}")
                    if {ports[path.a].role, ports[path.b].role} & {"data", "pe"}:
                        raise ValueError(f"MECHANISM_NON_SWITCHABLE_PORT {key}")
                    evidence(path.source, key)
        phases = {x.id: x.phase for x in project.potentials}
        nets = {x.id: phases[x.potential] for x in project.nets}
        connected = {end: nets[w.net] for w in project.wires for end in (w.a, w.b)}
        for a in self.assignments:
            source = evidence(a.source, a.port)
            port = required(ports, a.port, "phase assignment")
            if port.device != a.device or port.role != "line":
                raise ValueError(f"PHASE_ASSIGNMENT_OWNER {a.port}")
            if a.pin is not None and (
                port.physical_pin != a.pin
                or source.kind != "manufacturer"
                or port.pin_source != a.source
            ):
                raise ValueError(f"PHASE_ASSIGNMENT_PIN {a.port}")
            if a.port not in connected or not connected[a.port]:
                raise ValueError(f"PHASE_ASSIGNMENT_UNRESOLVED {a.port}")
            if connected[a.port].casefold() != a.phase.casefold():
                raise ValueError(f"PHASE_ASSIGNMENT_MISMATCH {a.port}")


def by_path(project):
    coupling = getattr(project, "coupling", None)
    if coupling is None:
        return {}
    return {
        path: op
        for op in coupling.mechanisms
        for path in (*op.main, *op.auxiliary, op.coil)
        if path
    }
