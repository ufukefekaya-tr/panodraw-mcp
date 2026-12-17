"""Read-only local document checks. Never open paths supplied by the model."""

from collections import Counter, defaultdict
from typing import Literal

from .integrity import require_integrity
from .model import index
from .project_codec import ProjectV2, parse_record
from .store import Workspace, digest, file_digest, json_bytes
from .terminal_checks import terminal_checks

Section = Literal["documents", "pins", "gaps", "proposals", "terminal_conflicts"]


def check_document(workspace, sha):
    if not sha:
        return "NOT_RUN", "NO_DIGEST"
    path = workspace.inside("evidence", sha)
    if not path.exists():
        return "NOT_RUN", "MISSING_FILE"
    if not path.is_file():
        return "FAIL", "NOT_REGULAR_FILE"
    if file_digest(path) != sha:
        return "FAIL", "DIGEST_MISMATCH"
    return "PASS", "BYTE_MATCH"


def automation_evidence(workspace, p):
    ids = set()
    for r in getattr(p, "automation", ()):
        for ctrl in r.controllers:
            if ctrl.profile:
                ids.update((ctrl.profile.terminals, ctrl.profile.addresses))
        ids.update(e.source for link in r.links for e in (link.a, link.b))
        ids.update(x.feedback.source for x in r.axes if x.feedback)
    result = []
    for src in p.sources:
        if src.id in ids and src.kind == "manufacturer":
            status, reason = check_document(workspace, src.document_sha256)
            result.append(dict(source=src.id, status=status, reason=reason))
    return result


def require_automation_evidence(workspace, p):
    for item in automation_evidence(workspace, p):
        if item["status"] != "PASS":
            raise ValueError(f"AUTOMATION_DOCUMENT {item['source']} {item['reason']}")


def _gaps(workspace, project, pins, proposals):
    origin = project.migration
    if not origin or not origin.mapping_sha256:
        return []
    payload = workspace.inside(
        "projects", project.id, "migration", "crosswalk.json"
    ).read_bytes()
    if digest(payload) != origin.crosswalk_sha256:
        raise ValueError("MIGRATION_AUDIT_MISMATCH")
    values = parse_record(payload)["external"]["values"]
    # Join by accepted source pointer only, never by tag, port name or net.
    # A later declaration has no authority over a historic migration record.
    current = {pin["pointer"]: {"kind": "pin", **pin} for pin in pins}
    current.update(
        {
            item["pointer"]: {"kind": "proposal", **item}
            for item in proposals
            if item["origin"] == "imported"
        }
    )
    return [
        dict(pointer=k, **values[k], current=current.get(k))
        for k in sorted(values)
        if values[k]["disposition"] in {"unresolved", "proposed"}
    ]


def _pin_rows(project, documents):
    by_port = defaultdict(list)
    for wire in project.wires:
        for endpoint in (wire.a, wire.b):
            by_port[endpoint].append(wire.id)
    ports = index(project, "ports")
    for pin in project.imported.pins:
        port = ports.get(pin.port)
        if pin.open:
            binding = "OPEN_DECLARATION"
        elif port.physical_pin is None:
            binding = "UNBOUND"
        else:
            # Workspace.read and require_integrity have checked owner, pin,
            # source, source digest and the archived manufacturer/model.
            binding = "BOUND"
        yield dict(
            **pin.model_dump(mode="json"),
            binding=binding,
            document_check=documents[pin.source]["check"],
            wires=sorted(by_port.get(pin.port, ())),
        )


def evidence_report(
    workspace: Workspace, project_id, expected_sha256, section: Section, offset, limit
):
    if offset < 0 or not 1 <= limit <= 200:
        raise ValueError("INVALID_REPORT_WINDOW")
    project, sha = workspace.read(project_id)
    if expected_sha256 is not None and sha != expected_sha256:
        raise ValueError("STALE_MODEL")
    require_integrity(project)
    v2 = isinstance(project, ProjectV2)
    classes = (
        project.imported.source_classes | project.declarations.source_classes
        if v2
        else {}
    )
    checks = {}
    documents = {}
    for src in sorted(project.sources, key=lambda s: s.id):
        key = src.document_sha256
        if key not in checks:
            checks[key] = check_document(workspace, key)
        check, reason = checks[key]
        documents[src.id] = dict(
            source=src.id,
            kind=src.kind,
            classification=classes.get(src.id),
            document_sha256=key,
            check=check,
            reason=reason,
        )
    pins = list(_pin_rows(project, documents)) if v2 else []
    proposals = []
    if v2:
        for origin in ("imported", "declarations"):
            proposals.extend(
                dict(**item.model_dump(mode="json"), origin=origin)
                for item in getattr(project, origin).proposals
            )
    label_rules, conflicts = terminal_checks(workspace, project)
    tables = dict(
        documents=list(documents.values()),
        pins=pins,
        gaps=_gaps(workspace, project, pins, proposals) if v2 else [],
        proposals=proposals,
        terminal_conflicts=conflicts,
    )
    rows = tables[section]
    return dict(
        model_sha256=sha,
        evidence_sha256=digest(json_bytes([sha, documents])),
        totals={name: len(values) for name, values in tables.items()},
        terminal_checks=label_rules,
        document_checks=dict(Counter(d["check"] for d in documents.values())),
        pin_bindings=dict(Counter(x["binding"] for x in pins)),
        proposed_wire_count=len(project.proposed_wires),
        section=section,
        total=len(rows),
        rows=rows[offset : offset + limit],
        qualification="NOT_ASSESSED",
        construction_release=False,
    )
