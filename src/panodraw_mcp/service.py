"""One service surface for the CLI and MCP."""

from __future__ import annotations

from datetime import date
from itertools import islice
from pathlib import Path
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
from .automation_request import Automation
from .behavior import HoldingCircuit, contacts, holding_test
from .briefs import Answer, Brief, Intent, pending_ids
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
from .evidence import Section, automation_evidence, evidence_report
from .integrity import number_key, require_integrity
from .io_profiles import CONFIGURATIONS
from .mechanisms import Coupling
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
from .parts import PartRequest, Replacement, compare_parts, resolve, search_parts
from .project_codec import EngineeringDeclarations, ProjectV2, decode_project
from .report_links import list_changes, row_changes
from .review import Candidate, Decision, ReviewGoal, review, review_summary
from .scene import make_scene
from .starter_request import DirectStart, StarterRecord, decision_digest
from .store import Workspace, json_bytes
from .symbols import SymbolSelections, builtin_library, path_variants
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
        "id": "automation/v1",
        "family": "plc_io",
        "title": "VFD, servo, PLC I/O, field valves and network links",
        "source": "Panodraw functional template v1",
        "model_schema": Automation.model_json_schema(),
    },
    {
        "id": "direct_start/v1",
        "family": "direct_start",
        "title": "Three-phase direct starting with DC holding and overload feedback",
        "source": "Panodraw functional template v1",
        "model_schema": DirectStart.model_json_schema(),
    },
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


class AddAutomation(Record):
    op: Literal["automation"]
    request: Automation


class AddDirectStart(Record):
    op: Literal["direct_start"]
    request: DirectStart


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


class AddRequest(Record):
    op: Literal["request"]
    intent: Intent


class RecordAnswers(Record):
    op: Literal["answers"]
    intent_id: Key
    answers: Annotated[list[Answer], Field(min_length=1)]


class SetCoupling(Record):
    op: Literal["coupling"]
    value: Coupling


class SetSymbols(Record):
    op: Literal["symbols"]
    value: SymbolSelections


Command = Annotated[
    Upsert
    | Remove
    | AddMotor
    | AddDirectStart
    | AddAutomation
    | AddFieldLink
    | AddDrive
    | AddCableLink
    | AddRS485
    | SetProfile
    | SetDeclarations
    | AddRequest
    | RecordAnswers
    | SetCoupling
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
        open_requirements=[r.id for r in p.requirements if r.input_needed]
        + pending_ids(p),
        construction_release=False,
    )


def terminal_plan(p):
    """Expose missing terminal data and separate printed documents to clients."""
    used = {pin for wire in p.wires for pin in (wire.a, wire.b)}
    proposed = {pin for w in p.wires if w.id in p.proposed_wires for pin in (w.a, w.b)}
    count = len(p.terminals)
    inner = sum(t.inner not in used for t in p.terminals)
    outer = sum(t.outer not in used for t in p.terminals)
    return {
        "strips": len(p.strips),
        "terminals": count,
        "open_inner": inner,
        "open_outer": outer,
        **(
            {
                "proposed_inner": sum(t.inner in proposed for t in p.terminals),
                "proposed_outer": sum(t.outer in proposed for t in p.terminals),
            }
            if proposed
            else {}
        ),
        "pdf": "lists/terminal-plan.pdf" if count else None,
        "table": "lists/terminals.csv",
    }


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
            "evidence",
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
        section: Section = "documents",
        offset: int = 0,
        limit: int = 50,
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
        if operation == "evidence":
            return evidence_report(
                self.workspace, project_id, expected_sha256, section, offset, limit
            )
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
            if (
                project_version == "v2"
                and profile is not None
                and "columns" not in profile.model_fields_set
            ):
                profile = profile.model_copy(update={"columns": 10})
            p = cls(
                id=project_id,
                title=title,
                document=document,
                issue_date=date_value,
                profile=profile
                or Profile(columns=10 if project_version == "v2" else 8),
            )
            return info(*self.workspace.create(p))
        p, sha = self.workspace.read(project_id)
        return {
            **info(p, sha),
            "review": review_summary(self.workspace, project_id, sha),
        }

    def requirements(
        self, project_id: Key, propose: Intent | None = None
    ) -> dict[str, Any]:
        p, sha = self.workspace.read(project_id)
        if propose and not isinstance(p, ProjectV2):
            raise ValueError("V2_REQUEST_REQUIRED")
        return {
            "model_sha256": sha,
            "automation_documents": automation_evidence(self.workspace, p),
            "automation_groups": [
                dict(
                    id=r.id,
                    intent_id=r.intent_id,
                    source=r.source,
                    controllers=[x.id for x in r.controllers],
                    axes=[x.id for x in r.axes],
                    channels=[x.id for x in r.circuits],
                    nodes=[x.id for x in r.nodes],
                    links=[x.id for x in r.links],
                )
                for r in getattr(p, "automation", ())
            ],
            "briefs": [b.summary() for b in getattr(p, "briefs", [])],
            "direct_starts": [
                {**s.model_dump(mode="json"), "decision_current": s.current(p)}
                for s in getattr(p, "direct_starts", [])
            ],
            "proposal": Brief(intent=propose).summary() if propose else None,
            "requirements": [x.model_dump() for x in p.requirements],
            "electrical_evidence": check(p, "electrical")["rules"],
        }

    def catalog(
        self,
        query: str = "",
        project_id: Key | None = None,
        include_geometry: bool = False,
        part: PartRequest | None = None,
        replacement: Replacement | None = None,
    ) -> dict[str, Any]:
        if replacement is not None and part is None:
            raise ValueError("PART_REPLACEMENT_NEEDS_SOURCE")
        if part is not None:
            if query or project_id is not None or include_geometry:
                raise ValueError("PART_LOOKUP_MUST_BE_SEPARATE")
            if replacement is not None:
                return compare_parts(self.workspace, part, replacement)
            return resolve(self.workspace, part)
        q = query.casefold()
        libraries = [builtin_library()]
        if project_id:
            project, _ = self.workspace.read(project_id)
            selections = getattr(project, "symbols", None)
            if selections is not None and selections.external:
                libraries.append(selections.external)
        return {
            "parts": search_parts(query),
            "io_configurations": [
                dict(
                    profile=key,
                    manufacturer=cfg.manufacturer,
                    model=cfg.model,
                    pins_sha256=cfg.pin_digest,
                    addresses_sha256=cfg.address_digest,
                    scope="VOLTAGE_EXAMPLE_ONLY",
                    requires_explicit_selection=True,
                )
                for key, cfg in CONFIGURATIONS.items()
                if q
                in f"{key} {cfg.manufacturer} {cfg.model} automation plc_io".casefold()
            ],
            "path_variants": [
                symbol.model_dump(
                    mode="json", exclude=None if include_geometry else {"geometry"}
                )
                for symbol in path_variants().values()
                if q in f"{symbol.id} {symbol.title} {symbol.family}".casefold()
            ],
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
            expanded = set()
            automation = False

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
                elif isinstance(cmd, (AddRequest, RecordAnswers)):
                    if not isinstance(p, ProjectV2):
                        raise ValueError("V2_REQUEST_REQUIRED")
                    if isinstance(cmd, AddRequest):
                        data["briefs"].append(
                            Brief(intent=cmd.intent).model_dump(mode="json")
                        )
                    else:
                        briefs = {b["intent"]["id"]: b for b in data["briefs"]}
                        brief = required(briefs, cmd.intent_id, "answers")
                        prior = {a["question"]: a for a in brief["answers"]}
                        answers = {
                            a.question: a.model_dump(mode="json") for a in cmd.answers
                        }
                        if len(answers) != len(cmd.answers):
                            raise ValueError("DUPLICATE_ANSWER")
                        prior.update(answers)
                        brief["answers"] = [prior[k] for k in sorted(prior)]
                elif isinstance(cmd, SetCoupling):
                    if not isinstance(p, ProjectV2):
                        raise ValueError("V2_COUPLING_REQUIRED")
                    data["coupling"] = cmd.value.model_dump(mode="json")
                elif isinstance(cmd, SetSymbols):
                    if not isinstance(p, ProjectV2):
                        raise ValueError("V2_SYMBOLS_REQUIRED")
                    data["symbols"] = cmd.value.model_dump(mode="json")
                else:
                    temp = decode_project(json_bytes(materialize()))
                    if isinstance(cmd, AddAutomation):
                        if not isinstance(temp, ProjectV2):
                            raise ValueError("V2_AUTOMATION_REQUIRED")
                        from .automation_group import expand as expand_automation

                        generated, additions = expand_automation(temp, cmd.request)
                        prior = data.get("coupling") or {}
                        data["coupling"] = {
                            key: prior.get(key, []) + rows
                            for key, rows in additions.items()
                        }
                        data.setdefault("automation", []).append(
                            cmd.request.model_dump(mode="json")
                        )
                        automation = True
                    elif isinstance(cmd, AddDirectStart):
                        if not isinstance(temp, ProjectV2):
                            raise ValueError("V2_DIRECT_START_REQUIRED")
                        from .starters import expand

                        req = cmd.request
                        req.decision(temp)
                        generated, additions = expand(req)
                        prior = data.get("coupling") or {}
                        data["coupling"] = {
                            key: prior.get(key, []) + additions[key]
                            for key in ("mechanisms", "assignments", "holding")
                        }
                        record = StarterRecord(
                            request=req,
                            decision_sha256=decision_digest(temp, req),
                            coils=[row["coil"] for row in additions["holding"]],
                        )
                        data.setdefault("direct_starts", []).append(
                            record.model_dump(mode="json")
                        )
                        expanded.add(req.id)
                    else:
                        generated = TEMPLATES[type(cmd)](temp, cmd.request)
                    for table, rows in generated.items():
                        for row in rows:
                            if row["id"] in tables[table]:
                                raise ValueError(f"TEMPLATE_ID_COLLISION {row['id']}")
                            tables[table][row["id"]] = row
            candidate = materialize()
            if (
                expanded
                or automation
                or candidate["diagrams"]
                or candidate["wires"]
                and candidate.get("symbols")
            ):
                preview = decode_project(json_bytes(candidate))
                preview._proposed_wires = p.proposed_wires
                require_integrity(preview)
                if automation:
                    if check(preview, "connectivity")["status"] == "FAIL":
                        raise ValueError("AUTOMATION_CONNECTIVITY")
                if expanded:
                    if any(
                        not r.current(preview)
                        for r in preview.direct_starts
                        if r.request.id in expanded
                    ):
                        raise ValueError("DIRECT_START_DECISION_CHANGED")
                    if check(preview, "connectivity")["status"] == "FAIL":
                        raise ValueError("DIRECT_START_CONNECTIVITY")
                inspect_layout(make_scene(preview))
            return info(*self.workspace.commit(p, sha, candidate))

    def connectivity(
        self,
        project_id: Key,
        start: Key | None = None,
        end: Key | None = None,
        mode: Literal["physical", "functional", "conducting", "holding"] = "physical",
        operated: list[Key] | None = None,
        circuit: HoldingCircuit | None = None,
    ) -> dict[str, Any]:
        p, sha = self.workspace.read(project_id)
        if mode != "conducting" and operated is not None:
            raise ValueError("STATE_REQUIRES_CONDUCTING_MODE")
        if mode == "holding":
            if circuit is None or start or end:
                raise ValueError("HOLDING_CIRCUIT_REQUIRED")
            require_integrity(p)
            return dict(model_sha256=sha, **holding_test(p, circuit))
        if circuit is not None:
            raise ValueError("UNEXPECTED_HOLDING_CIRCUIT")
        if mode == "conducting" and operated is None:
            raise ValueError("EXPLICIT_STATE_REQUIRED")
        if start is None and mode != "physical":
            raise ValueError("TRACE_START_REQUIRED")
        if start is None:
            if end is not None:
                raise ValueError("TRACE_START_REQUIRED")
            return dict(
                model_sha256=sha,
                nets=sorted(x.id for x in p.nets),
                wires=[
                    w.model_dump()
                    for w in p.wires
                    if w.medium == "conductor" and w.id not in p.proposed_wires
                ],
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
                        "proposed_wires": [
                            w.model_dump() for w in p.wires if w.id in p.proposed_wires
                        ],
                    }
                    if isinstance(p, ProjectV2)
                    else {}
                ),
                terminal_links=[t.model_dump() for t in p.terminals],
            )
        ports = index(p, "ports")
        required(ports, start, "trace.start")
        adjacency = graph(p) if mode == "physical" else contacts(p, operated)
        paths = reachable(adjacency, start)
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
        return validation_report(p, sha, scope, readback, workspace=self.workspace)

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
            p, sha = self.workspace.read(project_id)
            if sha != expected_sha256:
                raise ValueError("STALE_MODEL")
            package = build(self.workspace, project_id, build_id, expected_sha256)
            return {
                **package,
                "project_pdf": str(Path(package["path"]) / "project.pdf"),
                "terminal_plan": terminal_plan(p),
            }
        p, sha = self.workspace.read(project_id)
        require_integrity(p)

        def planned(view):
            pages = make_scene(p, view)
            if getattr(p, "coupling", None) is not None:
                inspect_layout(pages)
            return pages

        from .document import sheet_info

        views = {v: [sheet_info(p, pg) for pg in planned(v)] for v in VIEWS}
        return {
            "model_sha256": sha,
            "profiles": views,
            "project_pdf": "project.pdf",
            "terminal_plan": terminal_plan(p),
        }

    def reports(
        self,
        project_id: Key,
        name: Literal[
            "bom",
            "wires",
            "cables",
            "cores",
            "terminals",
            "io",
            "network",
            "module_bus",
        ],
        offset: int = 0,
        limit: int = 100,
        older_sha256: Digest | None = None,
    ) -> dict[str, Any]:
        if offset < 0 or limit < 1 or limit > 1000:
            raise ValueError("INVALID_REPORT_WINDOW")
        p, sha = self.workspace.read(project_id)
        rows = list_rows(p)[name]
        if older_sha256 is not None:
            old = next(
                (r for r, d in self.workspace.history(p, sha) if d == older_sha256),
                None,
            )
            if old is None:
                raise ValueError("UNKNOWN_REVISION")
            changes = list(row_changes(list_rows(old)[name], rows))
            return dict(
                model_sha256=sha,
                older_sha256=older_sha256,
                total=len(changes),
                rows=changes[offset : offset + limit],
            )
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
            "older_sha256": older_sha256,
            "report_changes": list_changes(list_rows(old), list_rows(p)),
            "changes": changes,
            "profile_changed": old.profile != p.profile,
            "briefs_changed": getattr(old, "briefs", []) != getattr(p, "briefs", []),
            "coupling_changed": getattr(old, "coupling", None)
            != getattr(p, "coupling", None),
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
        plot = result["profiles"]["TECHNICAL"].get("plot_audit", {})
        return {
            **result,
            "checks": {
                "file_integrity": result["status"],
                "plotted_connections": plot.get("status", "NOT_RUN"),
                "plotted_pe_path": plot.get("protective_bonding", {}).get(
                    "status", "NOT_RUN"
                ),
                "independent_review": summary["status"],
                "conformity": "NOT_ASSESSED",
            },
            "review": summary,
        }
