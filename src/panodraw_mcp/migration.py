"""Hash-bound migration to a separate project. Imported facts are never executable."""

import tempfile
from collections import Counter
from pathlib import Path

from .integrity import require_claim_continuity, require_integrity
from .model import RECORD_TYPES, Project
from .project_codec import ImportedFacts, ProjectV2, decode_project, parse_record
from .reconciliation import Mapping, compare
from .store import Workspace, digest, json_bytes, slug


def _escape(value):
    return str(value).replace("~", "~0").replace("/", "~1")


def _inventory(data):
    values = {}
    for table, rows in data.items():
        if table in RECORD_TYPES and rows:
            for row in rows:
                values[f"/{table}/{row['id']}"] = digest(json_bytes(row))
        else:
            values[f"/{table}"] = digest(json_bytes(rows))
    return values


def _reconcile(snapshot: bytes, mapping: bytes, inventory, project):
    source = parse_record(snapshot)
    parse_record(mapping)
    spec = Mapping.model_validate_json(mapping)
    if not source or digest(snapshot) != spec.source_sha256:
        raise ValueError("MAPPING_SOURCE_MISMATCH")
    rows = {r.pointer: r for r in spec.rows}
    if len(rows) != len(spec.rows):
        raise ValueError("DUPLICATE_SOURCE_POINTER")
    targets = set()
    for row in spec.rows:
        if row.disposition in {"mapped", "alias"}:
            if row.target not in inventory:
                raise ValueError(f"UNKNOWN_TARGET {row.pointer}")
            if row.disposition == "mapped":
                if row.target in targets:
                    raise ValueError(f"MAPPING_TARGET_COLLISION {row.target}")
                targets.add(row.target)
        elif row.target is not None:
            raise ValueError("UNBOUND_DISPOSITION_HAS_TARGET")
    if any(r.disposition == "alias" and r.target not in targets for r in spec.rows):
        raise ValueError("ORPHAN_ALIAS")

    covered = {}

    def visit(value, pointer):
        if pointer in rows:
            covered[pointer] = value
        elif isinstance(value, (list, dict)) and value:
            children = value.items() if isinstance(value, dict) else enumerate(value)
            for key, child in children:
                visit(child, f"{pointer}/{_escape(key)}")
        else:
            raise ValueError(f"UNMAPPED_SOURCE {pointer}")

    for key, value in source.items():
        visit(value, f"/{_escape(key)}")
    if rows.keys() != covered.keys():
        raise ValueError("ORPHAN_OR_OVERLAPPING_SOURCE_POINTER")
    for pointer, row in rows.items():
        if not row.target:
            continue
        if (
            row.target.count("/") != 2
            or pointer.count("/") < 2
            or isinstance(covered[pointer], list)
        ):
            raise ValueError(f"MAPPING_REQUIRES_INDIVIDUAL_RECORD {pointer}")
        domain = pointer.split("/")[1]
        if domain in RECORD_TYPES and not row.target.startswith(f"/{domain}/"):
            raise ValueError(f"INCOMPATIBLE_TARGET_CLASS {pointer}")
    facts, checked = compare(project, spec, covered, source)
    values = {
        pointer: dict(
            **row.model_dump(mode="json", exclude={"pointer"}),
            source_sha256=digest(json_bytes(covered[pointer])),
            target_sha256=inventory.get(row.target),
            comparison="PROPOSED_ENDPOINTS_ONLY"
            if row.disposition == "proposed" and pointer in checked
            else (
                "STRUCTURAL_MATCH"
                if spec.document_source
                else "STRUCTURAL_MATCH_UNBOUND"
            )
            if pointer in checked
            else "DECLARED_UNVERIFIED",
        )
        for pointer, row in rows.items()
    }
    # A proposed interface may be represented by several physical fragments.
    # Carry the most restrictive declaration across the whole wire identity.
    proposed_wires = sorted(
        {
            row.target.split("/")[-1]
            for pointer, row in rows.items()
            if row.target
            and row.target.startswith("/wires/")
            and isinstance(covered[pointer], dict)
            and covered[pointer].get("connection_class") == "PROPOSED_INTERFACE"
        }
    )
    return (
        dict(
            roots=len(source),
            document_source=spec.document_source,
            counts=dict(Counter(r.disposition for r in spec.rows)),
            values=values,
        ),
        facts,
        proposed_wires,
    )


def _plan(files, target, *, legacy_defaults=False):
    raw = files["v1.json"]
    old = decode_project(raw)
    if type(old) is not Project or old.id == target:
        raise ValueError("DISTINCT_TARGET_AND_V1_SOURCE_REQUIRED")
    require_integrity(old)
    data = old.model_dump(mode="json")
    if legacy_defaults:
        # Reproduce the earlier serializer for audit only. This schema could
        # not carry a spare flag, even an explicitly supplied false value.
        if any("spare" in core.model_fields_set for core in old.cores):
            raise ValueError("MIGRATION_AUDIT_MISMATCH")
        for core in data["cores"]:
            del core["spare"]
    inventory = _inventory(data)
    data.update(
        schema_version="panodraw.project/v2", id=target, revision=1, parent=None
    )
    external, facts, proposed_wires = (
        _reconcile(files["source.json"], files["mapping.json"], inventory, old)
        if "source.json" in files
        else (None, ImportedFacts(), [])
    )
    data["imported"] = facts.model_dump(mode="json")
    if legacy_defaults and data["imported"].pop("module_buses"):
        raise ValueError("MIGRATION_AUDIT_MISMATCH")
    values = external["values"] if external else {}
    crosswalk = json_bytes(
        dict(
            identity={
                key: dict(source_sha256=sha, target=key, target_sha256=sha)
                for key, sha in inventory.items()
                if key not in {"/id", "/parent", "/revision", "/schema_version"}
            },
            lineage={
                key: dict(
                    source_sha256=inventory[key],
                    target_sha256=digest(json_bytes(data[key[1:]])),
                )
                for key in ("/id", "/parent", "/revision", "/schema_version")
            },
            external=external,
        )
    )
    origin = dict(
        project_id=old.id,
        revision=old.revision,
        source_sha256=digest(raw),
        bundle_sha256=digest(files["source.json"]) if external else None,
        mapping_sha256=digest(files["mapping.json"]) if external else None,
        crosswalk_sha256=digest(crosswalk),
        unresolved=[
            key for key, row in values.items() if row["disposition"] == "unresolved"
        ],
        proposed=sum(row["disposition"] == "proposed" for row in values.values()),
        declared_only=sum(
            row["target"] is not None and row["comparison"] == "DECLARED_UNVERIFIED"
            for row in values.values()
        ),
    )
    plan_sha = digest(json_bytes(dict(origin=origin, target=data)))
    data["migration"] = dict(**origin, plan_sha256=plan_sha)
    model = json_bytes(data)
    candidate = decode_project(model)
    candidate._proposed_wires = frozenset(proposed_wires)
    require_claim_continuity(old, candidate)
    require_integrity(candidate)
    result = dict(
        source_project_id=old.id,
        source_sha256=digest(raw),
        target_project_id=target,
        model_sha256=digest(model),
        plan_sha256=plan_sha,
        crosswalk_sha256=digest(crosswalk),
        object_count=sum(len(getattr(old, t)) for t in RECORD_TYPES),
        source_roots=external["roots"] if external else 0,
        dispositions=external["counts"] if external else {},
        proposed_wires=proposed_wires,
        declared_only=origin["declared_only"],
        typed_comparisons=sum(
            row["comparison"] != "DECLARED_UNVERIFIED" for row in values.values()
        ),
        qualification="NOT_ASSESSED",
        document_source=external["document_source"] if external else None,
        construction_release=False,
    )
    return model, crosswalk, result


def _inputs(workspace, project_id, bundle_id):
    files = {
        "v1.json": workspace.inside(
            "projects", slug(project_id), "project.json"
        ).read_bytes()
    }
    if bundle_id is not None:
        for name in ("source.json", "mapping.json"):
            files[name] = workspace.inside(
                "imports", slug(bundle_id), name
            ).read_bytes()
    return files


def audit(workspace, p, sha):
    if not isinstance(p, ProjectV2) or not p.migration:
        raise ValueError("V2_MIGRATION_REQUIRED")

    def read(name):
        return workspace.inside("projects", slug(p.id), "migration", name).read_bytes()

    files = {"v1.json": read("v1.json")}
    if p.migration.mapping_sha256 is not None:
        files.update({n: read(n) for n in ("source.json", "mapping.json")})
    model, walk, result = _plan(files, p.id)
    first, initial = list(workspace.history(p, sha))[-1]
    if digest(model) != initial:
        # Both codecs must match the exact archived bytes and identity map.
        # No record is rewritten and all checks below remain mandatory.
        model, walk, result = _plan(files, p.id, legacy_defaults=True)
    if (
        first.revision != 1
        or digest(model) != initial
        or first.migration != p.migration
        or first.imported != p.imported
        or walk != read("crosswalk.json")
    ):
        raise ValueError("MIGRATION_AUDIT_MISMATCH")
    p._proposed_wires = frozenset(result["proposed_wires"])
    require_claim_continuity(first, p)
    return dict(
        **result, current_sha256=sha, current=sha == initial, archive_integrity="PASS"
    )


def migrate(
    workspace: Workspace, operation, project_id, target, expected, approval, bundle_id
):
    if operation == "migration_audit":
        return audit(workspace, *workspace.read(project_id))
    if not target or not expected:
        raise ValueError("MIGRATION_TARGET_AND_SOURCE_HASH_REQUIRED")
    target = slug(target)
    destination = workspace.inside("projects", target)

    def prepare():
        if destination.exists():
            raise FileExistsError("MIGRATION_TARGET_EXISTS")
        files = _inputs(workspace, project_id, bundle_id)
        if digest(files["v1.json"]) != expected:
            raise ValueError("STALE_MODEL")
        source = decode_project(files["v1.json"])
        if source.id != project_id:
            raise ValueError("PROJECT_ID_MISMATCH")
        for _ in workspace.history(source, expected):
            pass
        model, walk, result = _plan(files, target)
        return files, model, walk, result

    if operation == "migration_preview":
        return prepare()[-1]
    if operation != "migrate" or not approval:
        raise ValueError("MIGRATION_PLAN_HASH_REQUIRED")
    with workspace.lock():
        files, model, walk, result = prepare()
        if approval != result["plan_sha256"]:
            raise ValueError("STALE_MIGRATION_PLAN")
        with tempfile.TemporaryDirectory(
            prefix=".migration-", dir=destination.parent
        ) as name:
            stage = Path(name) / "project"
            archive = stage / "migration"
            archive.mkdir(parents=True)
            (stage / "project.json").write_bytes(model)
            for filename, content in {**files, "crosswalk.json": walk}.items():
                (archive / filename).write_bytes(content)
            if _inputs(workspace, project_id, bundle_id) != files:
                raise ValueError("STALE_MIGRATION_INPUT")
            if destination.exists():
                raise FileExistsError("MIGRATION_TARGET_EXISTS")
            stage.rename(destination)
        return result
