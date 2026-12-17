"""Schedule joins and row changes. Never group conductors by potential or caption."""

from collections import defaultdict

from .engineering import graph, reachable
from .model import index

TRACE_COLUMNS = {
    "wires": ("potential", "cable_tag", "core_label"),
    "terminals": ("inner_status", "inner_count", "outer_status", "outer_count"),
    "cables": (
        "core_ids",
        "wire_ids",
        "link_ids",
        "from_tags",
        "to_tags",
        "spare_core_ids",
        "unassigned_core_ids",
        "status",
    ),
    "cores": ("cable_tag", "number", "from_tag", "to_tag", "status"),
    "io": ("wire_ids", "terminal_tag", "outer_wire_ids", "targets", "status"),
}


def join_traces(project, tables, tag, peers):
    """Populate columns shared by the MCP, CLI and exported CSV/JSON schedules."""
    cables = index(project, "cables")
    cores = index(project, "cores")
    nets = index(project, "nets")
    potentials = index(project, "potentials")
    edges = index(project, "wires")
    strips = index(project, "strips")
    terminals = index(project, "terminals")
    by_cable = defaultdict(list)
    grouped = defaultdict(list)
    proposed = project.proposed_wires
    for key in sorted(edges):
        wire = edges[key]
        if wire.cable:
            by_cable[wire.cable].append(wire)
    for key in sorted(cores):
        grouped[cores[key].cable].append(cores[key])
    for row in tables["wires"]:
        wire = edges[row["id"]]
        row.update(
            potential=potentials[nets[wire.net].potential].label,
            cable_tag=cables[wire.cable].tag if wire.cable else None,
            core_label=cores[wire.core].label if wire.core else None,
        )

    def status(links):
        if not links:
            return "OPEN"
        count = sum(r["id"] in proposed for r in links)
        if count:
            return "PROPOSED" if count == len(links) else "MIXED"
        return "CONNECTED"

    for row in tables["terminals"]:
        for side in ("inner", "outer"):
            links = peers[row[side]]
            row[side + "_status"] = status(links)
            row[side + "_count"] = len(links)
    for row in tables["cores"]:
        wire = edges.get(row["wire"])
        if wire:
            state = "PROPOSED" if wire.id in proposed else "ASSIGNED"
        else:
            state = "SPARE" if row["spare"] else "UNASSIGNED"
        row.update(
            cable_tag=cables[row["cable"]].tag,
            number=wire.number if wire else None,
            from_tag=tag(wire.a) if wire else None,
            to_tag=tag(wire.b) if wire else None,
            status=state,
        )
    used = {w.core for w in project.wires if w.core}
    for row in tables["cables"]:
        parts = grouped[row["id"]]
        wires = by_cable[row["id"]]
        row.update(
            core_ids=" ".join(c.id for c in parts),
            wire_ids=" ".join(w.id for w in wires if w.medium == "conductor"),
            link_ids=" ".join(w.id for w in wires if w.medium == "cable_link"),
            from_tags=" | ".join(tag(w.a) for w in wires),
            to_tags=" | ".join(tag(w.b) for w in wires),
            spare_core_ids=" ".join(c.id for c in parts if c.spare),
            unassigned_core_ids=" ".join(
                c.id for c in parts if not c.spare and c.id not in used
            ),
            status=status([{"id": w.id} for w in wires]),
        )
    adjacency = (
        graph(project, include_proposed=True, typed_edges=True) if tables["io"] else {}
    )
    established = graph(project, typed_edges=True) if proposed and adjacency else {}
    for row in tables["io"]:
        term = terminals.get(row["terminal"])
        local = peers[row["port"]]
        remote = []
        invalid = indirect_proposal = False
        if term and local:
            seen = reachable(adjacency, row["port"], excluded=("terminal", term.id))
            invalid = term.inner not in seen or term.outer in seen
            if not invalid:
                remote = peers[term.outer]
                if proposed:
                    indirect_proposal = term.inner not in reachable(
                        established, row["port"], excluded=("terminal", term.id)
                    )
        state = status(local + remote)
        if row["spare"]:
            state = "SPARE"
        elif invalid:
            state = "INVALID_TERMINAL_PATH"
        elif not local or (term and not remote):
            state = "OPEN"
        elif indirect_proposal and state == "CONNECTED":
            state = "PROPOSED"
        row.update(
            wire_ids=" ".join(r["id"] for r in local),
            terminal_tag=(
                f"{strips[term.strip].enclosure}/{strips[term.strip].tag}:{term.position}"
                if term
                else None
            ),
            outer_wire_ids=" ".join(r["id"] for r in remote),
            targets=" | ".join(r["target"] for r in (remote if term else local)),
            status=state,
        )


def row_changes(before, after):
    """Compare projected values too, e.g. renamed devices on unchanged wire IDs."""
    a, b = ({x["id"]: x for x in rows} for rows in (before, after))
    for key in sorted(a.keys() | b.keys()):
        old, new = a.get(key), b.get(key)
        if old == new:
            continue
        if old and new:
            fields = sorted(
                k
                for k in old.keys() | new.keys()
                if k not in old or k not in new or old[k] != new[k]
            )
            operation = "changed"
        else:
            fields = []
            operation = "added" if new else "removed"
        yield dict(id=key, change=operation, fields=fields, before=old, after=new)


def list_changes(before, after):
    result = {}
    for name, rows in after.items():
        summary = dict(added=[], removed=[], changed=[], fields={})
        for delta in row_changes(before[name], rows):
            summary[delta["change"]].append(delta["id"])
            if delta["fields"]:
                summary["fields"][delta["id"]] = delta["fields"]
        result[name] = summary
    return result
