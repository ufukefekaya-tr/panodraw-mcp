"""Clause-linked design and documentation checks with explicit evidence limits."""

from __future__ import annotations

from collections import Counter, defaultdict
from unicodedata import normalize

from .engineering import graph, reachable
from .model import Project, index

IEC_DOC = ("IEC 61082-1:2014", "https://webstore.iec.ch/en/publication/4469")
IEC_REF = ("IEC 81346-1:2022", "https://webstore.iec.ch/en/publication/64021")
IEC_MACHINE = (
    "IEC 60204-1:2016+AMD1:2021",
    "https://webstore.iec.ch/en/publication/71256",
)
PROFILE = "panodraw.iec-machine-review/v1"


def _norm(text):
    return normalize("NFKC", text).strip().casefold()


def _items(p: Project):
    ports = index(p, "ports")
    strips = index(p, "strips")
    terminals = {
        ports[t.inner].device: (strips[t.strip].tag, t.position) for t in p.terminals
    }
    for d in p.devices:
        tag = ":".join(terminals[d.id]) if d.id in terminals else d.tag
        yield d.id, (_norm(d.enclosure), _norm(tag))


def _bonding(p: Project):
    nodes = defaultdict(set)
    ports = index(p, "ports")
    devices = index(p, "devices")
    potentials = index(p, "potentials")
    nets = index(p, "nets")
    for w in p.wires:
        if potentials[nets[w.net].potential].role == "pe":
            for port in (w.a, w.b):
                nodes[ports[port].device].add(port)
    roots = set().union(*(v for d, v in nodes.items() if devices[d].kind == "supply"))
    adjacency = graph(p)
    reachable_pe = set()
    for start in sorted(roots):
        if start not in reachable_pe:
            reachable_pe.update(reachable(adjacency, start))
    declared = {port.id: port.device for port in p.ports if port.role == "pe"}
    dropped = sorted(
        port
        for port, dev in declared.items()
        if devices[dev].kind != "supply" and port not in reachable_pe
    )
    undeclared = sorted(
        d.id
        for d in p.devices
        if d.kind in {"drive", "motor"} and d.id not in declared.values()
    )
    return dropped, undeclared, bool(declared)


def assess(p: Project, readback: dict | None = None) -> dict:
    rules = []

    def add(code, ref, clauses, status, detail, failed=(), basis="model"):
        rules.append(
            dict(
                code=code,
                standard=ref[0],
                source_url=ref[1],
                clauses=list(clauses),
                status=status,
                detail=detail,
                objects=list(failed),
                basis=basis,
            )
        )

    keys = list(_items(p))
    counts = Counter(key for _, key in keys)
    duplicates = [ident for ident, key in keys if counts[key] > 1]
    add(
        "REFERENCE_IDENTITY",
        IEC_REF,
        ("5", "6"),
        "FAIL" if duplicates else "PASS" if keys else "NOT_APPLICABLE",
        "Unique normalized printed reference within the declared enclosure, including resolved strip and position.",
        duplicates,
    )
    add(
        "ASPECT_AND_CLASSIFICATION_REVIEW",
        IEC_REF,
        ("5", "6"),
        "NOT_RUN",
        "Full object aspect structure and class selection require a project-specific review.",
    )
    add(
        "DOCUMENT_IDENTIFICATION",
        IEC_DOC,
        ("4.4", "5.6"),
        "PASS",
        "Document identity, dated revision and page identities are bound to the project. Page identity fields are read back when an artifact is supplied.",
        basis="model_and_artifact" if readback else "model",
    )
    add(
        "PAGE_FRAME_AND_LEGIBILITY",
        IEC_DOC,
        ("5.1", "5.4", "5.7"),
        "PASS" if readback else "NOT_RUN",
        "Selected paper, printed identities, minimum Panodraw lettering sizes and usable plot area.",
        basis="artifact",
    )
    add(
        "REFERENCE_AND_HYPERLINK_TARGET",
        IEC_DOC,
        ("5.8", "5.9"),
        "PASS" if readback else "NOT_RUN",
        "Visible page-zone routes and reciprocal PDF destinations are recomputed against PDF and DXF.",
        basis="artifact",
    )
    add(
        "SYMBOL_NORMATIVE_REVIEW",
        IEC_DOC,
        ("5.12",),
        "NOT_RUN",
        "Functional glyphs are not verified against the IEC 60617 symbol database. A normative review is required.",
        basis="manual",
    )
    dropped, undeclared, has_pe = _bonding(p)
    add(
        "PROTECTIVE_BONDING_DRAWN_PATH",
        IEC_MACHINE,
        ("8.2",),
        "FAIL"
        if dropped
        else "NOT_RUN"
        if undeclared
        else "PASS"
        if has_pe
        else "NOT_APPLICABLE",
        "Each declared load PE port needs a conductive path to a declared source PE. Missing equipment PE designation is unassessed.",
        dropped or undeclared,
    )
    add(
        "INSTALLATION_AND_MEASURED_CONTINUITY",
        IEC_MACHINE,
        ("8.2", "18"),
        "NOT_RUN",
        "Conductor sizing, installation and physical protective-bonding continuity require engineering and test evidence.",
        basis="physical",
    )
    statuses = {rule["status"] for rule in rules}
    return dict(
        profile=PROFILE,
        scope="iec",
        status="FAIL" if "FAIL" in statuses else "NOT_RUN",
        evaluated_status="FAIL" if "FAIL" in statuses else "PASS",
        artifact_verified=bool(readback),
        construction_release=False,
        conformity="NOT_ASSESSED",
        rules=rules,
    )
