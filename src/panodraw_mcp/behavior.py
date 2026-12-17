"""Functional and state-specific edges, independent of labels and coordinates."""

from itertools import product

from .engineering import graph, reachable
from .mechanisms import HoldingCircuit, by_path
from .model import index, required, unique


def contacts(p, operated=None):
    """No coil is a short. Thermal sensors retain their main sensing paths."""
    adjacency = graph(p)
    mapping = by_path(p)
    if operated is not None:
        unique(operated, "operated mechanism")
        unknown = set(operated) - {op.id for op in mapping.values()}
        if unknown:
            raise ValueError("UNKNOWN_MECHANISM " + " ".join(sorted(unknown)))
    for path in p.device_paths:
        if path.kind == "coil":
            continue
        if operated is not None:
            op = required(mapping, path.id, "mechanism")
            active = op.id in operated
            if path.kind == "breaker":
                closed = not active or op.kind == "thermal"
            else:
                closed = active == (path.kind == "normally_open")
            if not closed:
                continue
        adjacency.setdefault(path.a, []).append((path.b, "path/" + path.id))
        adjacency.setdefault(path.b, []).append((path.a, "path/" + path.id))
    return {key: sorted(edges) for key, edges in adjacency.items()}


def holding_test(p, spec: HoldingCircuit):
    """Validate one requested function, with independent expectations at each step."""
    operator = by_path(p)
    paths = index(p, "device_paths")
    ports = index(p, "ports")
    devices = index(p, "devices")
    src = required(index(p, "sources"), spec.source, "holding.source")
    if src.kind == "calculator":
        raise ValueError("HOLDING_EVIDENCE_REQUIRED")
    for endpoint in (spec.supply, spec.common):
        port = required(ports, endpoint, "control supply")
        if devices[port.device].kind not in {"supply", "boundary"}:
            raise ValueError("HOLDING_SUPPLY_OWNER")
    if (ports[spec.supply].role, ports[spec.common].role) not in {
        ("positive", "return"),
        ("line", "neutral"),
        ("line", "line"),
    } or spec.supply == spec.common:
        raise ValueError("HOLDING_SUPPLY_ROLE")
    for key, kind in [
        (spec.start, "normally_open"),
        (spec.stop, "normally_closed"),
        (spec.hold, "normally_open"),
        (spec.trip, "normally_closed"),
        (spec.coil, "coil"),
    ]:
        if required(paths, key, "holding path").kind != kind:
            raise ValueError(f"HOLDING_PATH_KIND {key}")
        required(operator, key, "holding mechanism")
    start, stop, trip, coil = [
        operator[k] for k in (spec.start, spec.stop, spec.trip, spec.coil)
    ]
    if (
        len({start.id, stop.id, trip.id, coil.id}) != 4
        or start.kind != "pushbutton"
        or stop.kind not in {"pushbutton", "emergency_stop"}
        or trip.kind not in {"thermal", "motor_protection", "breaker"}
        or spec.trip not in trip.auxiliary
        or spec.hold not in coil.auxiliary
        or coil.coil != spec.coil
    ):
        raise ValueError("HOLDING_OPERATOR_MISMATCH")
    winding = paths[spec.coil]
    physical = graph(p)
    left, right = paths[spec.start], paths[spec.hold]
    left_node = reachable(physical, left.a)
    right_node = reachable(physical, left.b)
    failures = []
    if not (
        (right.a in left_node and right.b in right_node)
        or (right.b in left_node and right.a in right_node)
    ):
        failures.append("HOLD_NOT_PARALLEL")
    table = {}
    for flags in product((False, True), repeat=4):
        pushed, stopped, tripped, prior = flags
        operated = [
            op.id
            for op, state in zip((start, stop, trip, coil), flags, strict=True)
            if state
        ]
        adjacency = contacts(p, operated)
        hot = reachable(adjacency, spec.supply)
        cold = reachable(adjacency, spec.common)
        if spec.common in hot:
            failures.append("SUPPLY_BRIDGED")
        if winding.b not in cold:
            failures.append("MISSING_COIL_RETURN")
        actual = winding.a in hot and winding.b in cold and spec.common not in hot
        if actual and pushed != prior:
            for key in (spec.stop, spec.trip, spec.start if pushed else spec.hold):
                if winding.a in reachable(
                    adjacency, spec.supply, excluded="path/" + key
                ):
                    failures.append("REQUIRED_CONTACT_BYPASSED/" + key)
        table[flags] = actual
        if actual != ((pushed or prior) and not (stopped or tripped)):
            failures.append("CONTACT_LOGIC_MISMATCH")
    history = []
    on = False
    for event, expected in [
        ("idle", False),
        ("start", True),
        ("release", True),
        ("stop", False),
        ("release", False),
        ("start", True),
        ("trip", False),
        ("reset", False),
        ("start", True),
        ("loss", False),
        ("restore", False),
    ]:
        on = (
            event != "loss"
            and table[event == "start", event == "stop", event == "trip", on]
        )
        history.append(dict(event=event, energized=on, expected=expected))
        if on != expected:
            failures.append("SEQUENCE_MISMATCH")
    return dict(
        status="FAIL" if failures else "PASS",
        violations=sorted(set(failures)),
        states=len(table),
        sequence=history,
        scope="declared_holding_logic",
        engineering_qualification="NOT_RUN",
    )
