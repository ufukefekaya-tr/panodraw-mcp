"""Verify declared direct starters against the live circuit, independent of print labels."""

from collections import defaultdict

from .engineering import graph, reachable
from .starters import expand


def _sections(adjacency, ports):
    """Represent each connected component by its first starter port."""
    sections = {}
    for port in sorted(ports):
        if port not in sections:
            members = reachable(adjacency, port).keys() & ports
            sections.update(dict.fromkeys(members, port))
    return sections


def _wiring(p, expected):
    # Cut at each required feedthrough so a wire around it is also a bypass.
    terminals = {t["id"] for t in expected["terminals"]}
    remaining = [t for t in p.terminals if t.id not in terminals]
    physical = graph(p.model_copy(update={"terminals": remaining}))
    required = defaultdict(list)
    for w in expected["wires"]:
        required[w["a"]].append((w["b"], w["id"]))
        required[w["b"]].append((w["a"], w["id"]))
    ports = set(required)
    live = _sections(physical, ports)
    for w in expected["wires"]:
        if live[w["a"]] != live[w["b"]]:
            yield f"DIRECT_START_OPEN {w['id']}"

    # A foreign contact may conduct even when the local holding test leaves
    # its operator idle. A side tap is valid unless it links distinct sections.
    paths = {path["id"] for path in expected["device_paths"]}
    for path in p.device_paths:
        if path.id not in paths and path.kind != "coil":
            physical.setdefault(path.a, []).append((path.b, path.id))
            physical.setdefault(path.b, []).append((path.a, path.id))
    design = _sections(required, ports)
    for port, other in _sections(physical, ports).items():
        if design[other] != design[port]:
            yield f"DIRECT_START_BYPASS {other} {port}"


def _matches(obj, row, fields):
    if obj is None or any(getattr(obj, k) != row[k] for k in fields if k in row):
        return False
    # Extra contacts are allowed. All declared poles must still share their operator.
    return all(
        set(row[k]) <= set(getattr(obj, k)) for k in ("main", "auxiliary") if k in row
    )


def _bindings(p, expected):
    for table, key, fields in (
        ("devices", "id", ("kind", "enclosure", "phase_count")),
        ("ports", "id", ("device", "role", "pe_origin")),
        ("terminals", "id", ("inner", "outer", "strip")),
        ("device_paths", "id", ("a", "b", "kind")),
        ("potentials", "id", ("role", "voltage_v", "current_type", "phase")),
        ("assignments", "port", ("device", "phase")),
        ("holding", "coil", ("supply", "common", "start", "stop", "hold", "trip")),
        ("mechanisms", "id", ("device", "kind", "coil")),
    ):
        records = getattr(p if hasattr(p, table) else p.coupling, table)
        actual = {getattr(row, key): row for row in records}
        for row in expected[table]:
            if not _matches(actual.get(row[key]), row, fields):
                yield f"DIRECT_START_MISMATCH {table}/{row[key]}"


def audit_starters(p) -> list[str]:
    if not getattr(p, "direct_starts", None):
        return []
    if p.coupling is None:
        return ["DIRECT_START_HOLDING_REQUIRED"]
    expected = defaultdict(list)
    issues = []
    for record in p.direct_starts:
        tables, coupling = expand(record.request)
        if set(record.coils) != {c["coil"] for c in coupling["holding"]}:
            issues.append(f"DIRECT_START_COILS {record.request.id}")
        for table, rows in (tables | coupling).items():
            expected[table].extend(rows)
    issues.extend(_bindings(p, expected))
    issues.extend(_wiring(p, expected))
    return sorted(set(issues))
