"""One service surface for the CLI and MCP."""

from __future__ import annotations

from datetime import date
from itertools import islice
from typing import Annotated, Any, Literal

from pydantic import Field, TypeAdapter

from .automation import (
    CableLink,
    DriveBranch,
    RS485Bus,
    cable_link,
    drive_branch,
    rs485_bus,
)
from .engineering import (
    FieldLink,
    MotorCurrent,
    MotorFeeder,
    check,
    estimate_scope,
    field_link,
    graph,
    motor_current,
    motor_feeder,
    reachable,
)
from .integrity import number_key, require_integrity
from .model import (
    RECORD_TYPES,
    Digest,
    Key,
    Profile,
    Project,
    Record,
    Text,
    index,
    required,
)
from .output import VIEWS, build, inspect_layout, list_rows, verify
from .project_codec import EngineeringDeclarations, ProjectV2, decode_project
from .review import Candidate, Decision, ReviewGoal, review, review_summary
from .scene import make_scene
from .store import Workspace, json_bytes
from .symbols import SymbolSelections, builtin_library
from .validation import validation_report

Table = Literal[
    "sources",
    "requirements",
    "devices",
    "ports",
    "device_paths",
    "potentials",
    "nets",
    "functions",
    "strips",
    "terminals",
    "cables",
    "cores",
    "wires",
    "network_segments",
    "channels",
    "diagrams",
]
Scope = Literal[
    "all", "connectivity", "electrical", "drawing", "safety", "layout", "release", "iec"
]

CATALOG = (
    {
        "id": "motor-feeder",
        "family": "motor_power",
        "title": "Three-phase functional motor feeder",
        "source": "Panodraw generic functional template v1",
        "model_schema": MotorFeeder.model_json_schema(),
    },
    {
        "id": "field-link",
        "family": "plc_io",
        "title": "Explicit PLC channel and field port through a feedthrough",
        "source": "Panodraw generic functional template v1",
        "model_schema": FieldLink.model_json_schema(),
    },
    {
        "id": "drive-branch",
        "family": "drive_power",
        "title": "Three-phase VFD or servo branch with segregated input and output",
        "source": "Panodraw generic functional template v1",
        "model_schema": DriveBranch.model_json_schema(),
    },
    {
        "id": "cable-link",
        "family": "network",
        "title": "Ethernet, EtherCAT or motor feedback connector link",
        "source": "Panodraw generic connection template v1",
        "model_schema": CableLink.model_json_schema(),
    },
    {
        "id": "rs485-bus",
        "family": "network",
        "title": "Linear RS-485 D1, D0 and common bus with specified cable segments",
        "source": "Panodraw generic connection template v1",
        "model_schema": RS485Bus.model_json_schema(),
    },
    {
        "id": "explicit-circuit",
        "family": "user_defined",
        "title": "Source-bound explicit graph",
        "tables": list(RECORD_TYPES),
    },
)


class Upsert(Record):
    op: Literal["upsert"]
    table: Table
    record: dict


class Remove(Record):
    op: Literal["remove"]
    table: Table
    id: Key


class AddMotor(Record):
    op: Literal["motor_feeder"]
    request: MotorFeeder


class AddFieldLink(Record):
    op: Literal["field_link"]
    request: FieldLink


class AddDrive(Record):
    op: Literal["drive_branch"]
    request: DriveBranch


class AddCableLink(Record):
    op: Literal["cable_link"]
    request: CableLink


class AddRS485(Record):
    op: Literal["rs485_bus"]
    request: RS485Bus


TEMPLATES = {
    AddMotor: motor_feeder,
    AddFieldLink: field_link,
    AddDrive: drive_branch,
    AddCableLink: cable_link,
    AddRS485: rs485_bus,
}


class SetProfile(Record):
    op: Literal["profile"]
    profile: Profile


class SetDeclarations(Record):
    op: Literal["declarations"]
    value: EngineeringDeclarations


class SetSymbols(Record):
    op: Literal["symbols"]
    value: SymbolSelections


Command = Annotated[
    Upsert
    | Remove
    | AddMotor
    | AddFieldLink
    | AddDrive
    | AddCableLink
    | AddRS485
    | SetProfile
    | SetDeclarations
    | SetSymbols,
    Field(discriminator="op"),
]


def info(p: Project, sha: str) -> dict[str, Any]:
    return dict(
        schema_version=p.schema_version,
        **({"reconciliation": p.reconciliation()} if isinstance(p, ProjectV2) else {}),
        id=p.id,
        title=p.title,
        document=p.document,
        revision=p.revision,
        issue_date=p.issue_date.isoformat(),
        model_sha256=sha,
        counts={name: len(getattr(p, name)) for name in RECORD_TYPES},
        open_requirements=[r.id for r in p.requirements if r.input_needed],
        construction_release=False,
    )


class Panodraw:
    def __init__(self, workspace: Workspace):
        self.workspace = workspace

    def project(
        self,
        operation: Literal[
            "create",
            "status",
            "list",
            "schema",
            "migration_preview",
            "migrate",
            "migration_audit",
        ],
        project_id: Key | None = None,
        title: Text | None = None,
        document: Text | None = None,
        issue_date: str | None = None,
        profile: Profile | None = None,
        target_project_id: Key | None = None,
        bundle_id: Key | None = None,
        expected_sha256: Digest | None = None,
        plan_sha256: Digest | None = None,
        project_version: Literal["v1", "v2"] = "v1",
    ) -> dict[str, Any]:
        if operation == "list":
            return {"projects": self.workspace.list()}
        if operation == "schema":
            from .migration import Mapping

            return {
                "project": Project.model_json_schema(),
                "project_v2": ProjectV2.model_json_schema(),
                "mapping": Mapping.model_json_schema(),
                "commands": TypeAdapter(list[Command]).json_schema(),
            }
        if project_id is None:
            raise ValueError("PROJECT_ID_REQUIRED")
        if operation in {"migration_preview", "migrate", "migration_audit"}:
            from .migration import migrate

            return migrate(
                self.workspace,
                operation,
                project_id,
                target_project_id,
                expected_sha256,
                plan_sha256,
                bundle_id,
            )
        if operation == "create":
            if title is None or document is None:
                raise ValueError("TITLE_AND_DOCUMENT_REQUIRED")
            date_value = date.fromisoformat(issue_date) if issue_date else date.today()
            cls = ProjectV2 if project_version == "v2" else Project
            p = cls(
                id=project_id,
                title=title,
                document=document,
                issue_date=date_value,
                profile=profile or Profile(),
            )
            return info(*self.workspace.create(p))
        p, sha = self.workspace.read(project_id)
        return {
            **info(p, sha),
            "review": review_summary(self.workspace, project_id, sha),
        }

    def requirements(self, project_id: Key) -> dict[str, Any]:
        p, sha = self.workspace.read(project_id)
        return {
            "model_sha256": sha,
            "requirements": [x.model_dump() for x in p.requirements],
            "electrical_evidence": check(p, "electrical")["rules"],
        }

    def catalog(
        self,
        query: str = "",
        project_id: Key | None = None,
        include_geometry: bool = False,
    ) -> dict[str, Any]:
        q = query.casefold()
        libraries = [builtin_library()]
        if project_id:
            project, _ = self.workspace.read(project_id)
            selections = getattr(project, "symbols", None)
            if selections is not None and selections.external:
                libraries.append(selections.external)
        return {
            "symbol_libraries": [
                {
                    **library.model_dump(mode="json", exclude={"symbols"}),
                    "sha256": library.digest(),
                    "qualification": "DECLARED_UNVERIFIED",
                    "symbols": [
                        symbol.model_dump(
                            mode="json",
                            exclude=None if include_geometry else {"geometry"},
                        )
                        for symbol in library.symbols
                        if q in f"{symbol.id} {symbol.title} {symbol.family}".casefold()
                    ],
                }
                for library in libraries
            ],
            "entries": [
                i
                for i in CATALOG
                if q in f"{i['id']} {i['title']} {i['family']}".casefold()
            ],
        }

    def design(
        self, project_id: Key, expected_sha256: Digest, commands: list[Command]
    ) -> dict[str, Any]:
        if not commands:
            raise ValueError("EMPTY_COMMANDS")
        with self.workspace.lock():
            p, sha = self.workspace.read(project_id)
            if sha != expected_sha256:
                raise ValueError("STALE_MODEL")
            data = p.model_dump(mode="json")
            tables = {k: {x["id"]: x for x in data[k]} for k in RECORD_TYPES}

            def materialize():
                return {
                    **data,
                    **{
                        k: [rows[id_] for id_ in sorted(rows)]
                        for k, rows in tables.items()
                    },
                }

            for cmd in commands:
                if isinstance(cmd, Upsert):
                    obj = TypeAdapter(RECORD_TYPES[cmd.table]).validate_json(
                        json_bytes(cmd.record)
                    )
                    tables[cmd.table][obj.id] = obj.model_dump(mode="json")
                elif isinstance(cmd, Remove):
                    required(tables[cmd.table], cmd.id, cmd.table)
                    del tables[cmd.table][cmd.id]
                elif isinstance(cmd, SetProfile):
                    data["profile"] = cmd.profile.model_dump(mode="json")
                elif isinstance(cmd, SetDeclarations):
                    if not isinstance(p, ProjectV2):
                        raise ValueError("V2_DECLARATIONS_REQUIRED")
                    data["declarations"] = cmd.value.model_dump(mode="json")
                elif isinstance(cmd, SetSymbols):
                    if not isinstance(p, ProjectV2):
                        raise ValueError("V2_SYMBOLS_REQUIRED")
                    data["symbols"] = cmd.value.model_dump(mode="json")
                else:
                    temp = decode_project(json_bytes(materialize()))
                    generated = TEMPLATES[type(cmd)](temp, cmd.request)
                    for table, rows in generated.items():
                        for row in rows:
                            if row["id"] in tables[table]:
                                raise ValueError(f"TEMPLATE_ID_COLLISION {row['id']}")
                            tables[table][row["id"]] = row
            candidate = materialize()
            if candidate["diagrams"] or candidate["wires"] and candidate.get("symbols"):
                preview = decode_project(json_bytes(candidate))
                require_integrity(preview)
                inspect_layout(make_scene(preview))
            return info(*self.workspace.commit(p, sha, candidate))

    def connectivity(
        self, project_id: Key, start: Key | None = None, end: Key | None = None
    ) -> dict[str, Any]:
        p, sha = self.workspace.read(project_id)
        if start is None:
            if end is not None:
                raise ValueError("TRACE_START_REQUIRED")
            return dict(
                model_sha256=sha,
                nets=sorted(x.id for x in p.nets),
                wires=[w.model_dump() for w in p.wires if w.medium == "conductor"],
                network_segments=[s.model_dump() for s in p.network_segments],
                **(
                    {
                        "reconciliation": p.reconciliation(),
                        "proposed_interfaces": [
                            item.model_dump(mode="json")
                            for item in p.imported.proposals + p.declarations.proposals
                        ],
                        "source_net_intents": [
                            n.model_dump(mode="json") for n in p.imported.net_intents
                        ],
                        "source_pin_claims": [
                            c.model_dump(mode="json") for c in p.imported.pins
                        ],
                        "terminal_bridges": p.imported.bridges,
                    }
                    if isinstance(p, ProjectV2)
                    else {}
                ),
                terminal_links=[t.model_dump() for t in p.terminals],
            )
        ports = index(p, "ports")
        required(ports, start, "trace.start")
        paths = reachable(graph(p), start)
        if end is None:
            return dict(model_sha256=sha, ports=sorted(paths))
        required(ports, end, "trace.end")
        if end not in paths:
            return dict(model_sha256=sha, connected=False, path=[])
        steps = []
        while end != start:
            previous, link = paths[end]
            steps.append(dict(link=link, from_port=previous, to_port=end))
            end = previous
        return dict(model_sha256=sha, connected=True, path=steps[::-1])

    def calculate(self, inputs: MotorCurrent) -> dict[str, Any]:
        assessment = estimate_scope(inputs)
        return {
            "status": "FAIL" if assessment["status"] == "FAIL" else "NOT_RUN",
            "method": "motor_input_current_estimate/v1",
            "current_a": motor_current(inputs),
            "scope_assessment": assessment,
            "assumptions": "Nominal steady input. Three-phase estimate assumes a balanced supply.",
            "engineering_qualification": "NOT_RUN",
            "inputs": inputs.model_dump(),
            "protection_selection": "NOT_RUN",
        }

    def numbering(
        self,
        project_id: Key,
        expected_sha256: Digest,
        start: int = 1,
        kind: Literal["wire", "device", "terminal", "cable"] = "wire",
        prefix: Text | None = None,
        ids: list[Key] | None = None,
    ) -> dict[str, Any]:
        if start < 1:
            raise ValueError("INVALID_START_NUMBER")
        if kind in {"device", "cable"} and prefix is None:
            raise ValueError("NUMBERING_PREFIX_REQUIRED")
        if kind != "wire" and not ids:
            raise ValueError("EXPLICIT_NUMBERING_TARGETS_REQUIRED")
        if ids and len(ids) != len(set(ids)):
            raise ValueError("DUPLICATE_NUMBERING_TARGET")
        if kind == "wire" and prefix is not None:
            raise ValueError("WIRE_NUMBERS_MUST_BE_NUMERIC")
        with self.workspace.lock():
            p, sha = self.workspace.read(project_id)
            if sha != expected_sha256:
                raise ValueError("STALE_MODEL")
            data = p.model_dump(mode="json")
            table, field = {
                "wire": ("wires", "number"),
                "device": ("devices", "tag"),
                "terminal": ("terminals", "position"),
                "cable": ("cables", "tag"),
            }[kind]
            rows = {row["id"]: row for row in data[table]}
            requested = sorted(rows) if ids is None else ids
            selected = [required(rows, key, "numbering.target") for key in requested]
            if kind == "wire":
                selected = [
                    row
                    for row in selected
                    if row[field] is None
                    and row["medium"] == "conductor"
                    and not (
                        isinstance(p, ProjectV2) and row["id"] in p.imported.bridges
                    )
                ]
            targets = {row["id"] for row in selected}

            def group(row):
                return (
                    row["strip"]
                    if kind == "terminal"
                    else row["enclosure"]
                    if kind == "device"
                    else ""
                )

            compare = number_key if kind == "wire" else str.casefold
            used = {
                (group(row), compare(row[field]))
                for row in rows.values()
                if row[field] and row["id"] not in targets
            }
            number = start
            assigned = {}
            for row in selected:
                value = f"{prefix or ''}{number}"
                while (group(row), compare(value)) in used:
                    number += 1
                    value = f"{prefix or ''}{number}"
                if row[field] != value:
                    row[field] = value
                    assigned[row["id"]] = value
                used.add((group(row), compare(value)))
                number += 1
            if not assigned:
                require_integrity(p)
            return {
                **(
                    info(*self.workspace.commit(p, sha, data))
                    if assigned
                    else info(p, sha)
                ),
                "assigned": assigned,
            }

    def validate(
        self, project_id: Key, scope: Scope = "all", build_id: Key | None = None
    ) -> dict[str, Any]:
        p, sha = self.workspace.read(project_id)
        if build_id is not None and scope not in {"all", "drawing", "iec"}:
            raise ValueError("BUILD_ID_REQUIRES_DRAWING_IEC_OR_ALL")
        readback = verify(self.workspace, project_id, build_id) if build_id else None
        if readback and (readback["model_sha256"] != sha or not readback["current"]):
            raise ValueError(
                "IEC_BUILD_REVISION_MISMATCH"
                if scope == "iec"
                else "BUILD_REVISION_MISMATCH"
            )
        return validation_report(p, sha, scope, readback)

    def drawing(
        self,
        project_id: Key,
        operation: Literal["plan", "build"] = "plan",
        build_id: Key | None = None,
        expected_sha256: Digest | None = None,
    ) -> dict[str, Any]:
        if operation == "build":
            if build_id is None or expected_sha256 is None:
                raise ValueError("BUILD_ID_AND_MODEL_HASH_REQUIRED")
            return build(self.workspace, project_id, build_id, expected_sha256)
        p, sha = self.workspace.read(project_id)
        require_integrity(p)
        views = {
            v: [
                {
                    "ordinal": pg.ordinal,
                    "family": pg.family,
                    "title": pg.title,
                    "representation": "functional" if pg.composed else "wiring",
                }
                for pg in make_scene(p, v)
            ]
            for v in VIEWS
        }
        return {"model_sha256": sha, "profiles": views}

    def reports(
        self,
        project_id: Key,
        name: Literal["bom", "wires", "cables", "cores", "terminals", "io", "network"],
        offset: int = 0,
        limit: int = 100,
    ) -> dict[str, Any]:
        if offset < 0 or limit < 1 or limit > 1000:
            raise ValueError("INVALID_REPORT_WINDOW")
        p, sha = self.workspace.read(project_id)
        rows = list_rows(p)[name]
        return dict(
            model_sha256=sha, total=len(rows), rows=rows[offset : offset + limit]
        )

    def revision(
        self,
        project_id: Key,
        operation: Literal["history", "diff", "restore"] = "history",
        older_sha256: Digest | None = None,
        expected_sha256: Digest | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        if operation == "restore":
            with self.workspace.lock():
                return self._revision(
                    project_id, operation, older_sha256, expected_sha256, limit
                )
        return self._revision(
            project_id, operation, older_sha256, expected_sha256, limit
        )

    def _revision(self, project_id, operation, older_sha256, expected_sha256, limit):
        p, sha = self.workspace.read(project_id)
        history = self.workspace.history(p, sha)
        if operation == "history":
            if not 1 <= limit <= 1000:
                raise ValueError("INVALID_HISTORY_WINDOW")
            return {
                "history": [
                    dict(revision=r.revision, sha256=d, parent=r.parent)
                    for r, d in islice(history, limit)
                ]
            }
        if older_sha256 is None:
            raise ValueError("OLDER_REVISION_REQUIRED")
        old = next((r for r, d in history if d == older_sha256), None)
        if old is None:
            raise ValueError("UNKNOWN_REVISION")
        if operation == "restore":
            if sha != expected_sha256:
                raise ValueError("STALE_MODEL")
            return info(*self.workspace.commit(p, sha, old.model_dump(mode="json")))
        changes = {}
        for table in RECORD_TYPES:
            a, b = index(old, table), index(p, table)
            changes[table] = dict(
                added=sorted(b.keys() - a.keys()),
                removed=sorted(a.keys() - b.keys()),
                changed=sorted(k for k in a.keys() & b.keys() if a[k] != b[k]),
            )
        return {
            "model_sha256": sha,
            "changes": changes,
            "profile_changed": old.profile != p.profile,
            "declarations_changed": getattr(old, "declarations", None)
            != getattr(p, "declarations", None),
        }

    def review(
        self,
        project_id: Key,
        operation: Literal["status", "start", "submit", "decide"] = "status",
        goal: ReviewGoal | None = None,
        candidate: Candidate | None = None,
        decision: Decision | None = None,
        expected_state_sha256: Digest | None = None,
    ) -> dict[str, Any]:
        return review(
            self.workspace,
            project_id,
            operation,
            goal,
            candidate,
            decision,
            expected_state_sha256,
        )

    def verify(self, project_id: Key, build_id: Key) -> dict[str, Any]:
        result = verify(self.workspace, project_id, build_id)
        _, current = self.workspace.read(project_id)
        summary = review_summary(self.workspace, project_id, current)
        if summary.get("manifest_sha256") not in (None, result["manifest_sha256"]):
            summary = {**summary, "status": "DIFFERENT_REVIEW_MANIFEST"}
        return {**result, "review": summary}
