"""Clause-linked design and documentation checks with explicit evidence limits."""

from __future__ import annotations

from collections import Counter, defaultdict
from unicodedata import normalize

from .engineering import reachable, rollup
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
    adjacency = defaultdict(list)
    devices = index(p, "devices")
    potentials = index(p, "potentials")
    nets = index(p, "nets")
    declared = {port.id: port.device for port in p.ports if port.role == "pe"}
    roots = {
        port.id
        for port in p.ports
        if port.id in declared
        and port.pe_origin
        and devices[port.device].kind in {"supply", "boundary"}
    }

    def edge(a, b, key):
        if a in declared and b in declared:
            adjacency[a].append((b, key))
            adjacency[b].append((a, key))

    for w in p.wires:
        if w.medium == "conductor" and potentials[nets[w.net].potential].role == "pe":
            edge(w.a, w.b, w.id)
    for terminal in p.terminals:
        edge(terminal.inner, terminal.outer, terminal.id)
    reachable_pe = set()
    for start in sorted(roots):
        if start not in reachable_pe:
            reachable_pe.update(reachable(adjacency, start))
    load_pe = declared.keys() - roots
    dropped = sorted(load_pe - reachable_pe) if roots else []
    mains = {port.device for port in p.ports if port.role == "line"}
    undeclared = sorted(
        d.id
        for d in p.devices
        if (
            d.kind in {"drive", "motor", "supply", "plc"}
            or (d.kind in {"load", "custom"} and d.id in mains)
        )
        and d.id not in declared.values()
    )
    return dropped, undeclared, roots, load_pe


def assess(p: Project, readback: dict | None = None) -> dict:
    rules = []
    verified = (
        readback is not None
        and readback.get("status") == "PASS"
        and readback.get("current") is True
    )
    technical = readback["profiles"]["TECHNICAL"] if verified else {}
    identity_errors = technical.get("identity_errors")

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
        "FAIL"
        if identity_errors
        else "PASS"
        if identity_errors == [] and technical.get("pages")
        else "NOT_RUN",
        "Check document, revision, date, sheet number and family text against verified title blocks.",
        [f"sheet/{i}" for i in identity_errors or ()],
        basis="model_and_artifact",
    )
    add(
        "PAGE_FRAME_AND_LEGIBILITY",
        IEC_DOC,
        ("5.1", "5.4", "5.7"),
        "NOT_RUN",
        "Package readback does not establish complete print legibility.",
        basis="artifact",
    )
    add(
        "REFERENCE_AND_HYPERLINK_TARGET",
        IEC_DOC,
        ("5.8", "5.9"),
        "NOT_RUN",
        "Independent reciprocal page-zone reconstruction is outstanding.",
        basis="artifact",
    )
    add(
        "PDF_LINK_DESTINATIONS",
        IEC_DOC,
        ("5.8", "5.9"),
        "PASS"
        if technical.get("pdf_links")
        else "NOT_APPLICABLE"
        if verified
        else "NOT_RUN",
        "Exported PDF destination counts, pages and coordinates match the planned links.",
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
    dropped, undeclared, origins, destinations = _bonding(p)
    add(
        "PROTECTIVE_BONDING_MODEL_PATH",
        IEC_MACHINE,
        ("8.2",),
        "FAIL" if dropped else "PASS" if origins and destinations else "NOT_RUN",
        f"PE model paths through conductors and feedthroughs. Explicit origins {len(origins)}, destinations {len(destinations)}. Missing origins or destinations are unassessed.",
        dropped,
    )
    if undeclared:
        add(
            "PROTECTIVE_BONDING_APPLICABILITY",
            IEC_MACHINE,
            ("8.2",),
            "NOT_RUN",
            "Equipment without a PE designation needs an applicability assessment.",
            undeclared,
        )
    add(
        "PROTECTIVE_BONDING_DRAWN_PATH",
        IEC_MACHINE,
        ("8.2",),
        "NOT_RUN",
        "The model graph and package readback do not independently trace the plotted PE path.",
        basis="artifact",
    )
    add(
        "INSTALLATION_AND_MEASURED_CONTINUITY",
        IEC_MACHINE,
        ("8.2", "18"),
        "NOT_RUN",
        "Conductor sizing, installation and physical protective-bonding continuity require engineering and test evidence.",
        basis="physical",
    )
    status = rollup(rules)
    return dict(
        profile=PROFILE,
        scope="iec",
        status=status,
        evaluated_status=status,
        artifact_verified=verified,
        construction_release=False,
        conformity="NOT_ASSESSED",
        rules=rules,
    )
