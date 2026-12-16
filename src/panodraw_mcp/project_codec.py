"""Read original revision bytes using their own project schema."""

import json
import math
from typing import Literal

from pydantic import Field

from .model import Digest, Key, Project, Record, Text
from .symbols import SymbolSelections


class MigrationOrigin(Record):
    project_id: Key
    revision: int
    source_sha256: Digest
    plan_sha256: Digest
    bundle_sha256: Digest | None
    mapping_sha256: Digest | None
    crosswalk_sha256: Digest
    unresolved: list[str]
    declared_only: int
    proposed: int


class PinBinding(Record):
    pointer: str
    device: Key
    port: Key | None
    source_port: Text
    pin: Text
    source: Key
    document_sha256: Digest
    locator: Text
    open: bool
    status: Literal["DECLARED_UNVERIFIED"] = "DECLARED_UNVERIFIED"


class ProposedInterface(Record):
    id: Text
    protocol: Text
    a: Text
    b: Text
    net: Text
    pointer: str
    status: Literal["PROPOSED"] = "PROPOSED"


class PortCapacity(Record):
    port: Key
    source: Key
    maximum: int = Field(ge=1)


class NetIntent(Record):
    id: Text
    pointer: str
    ports: list[Text]
    potential: Text
    role: Text | None
    status: Text | None


class SourceQuestion(Record):
    id: Key
    source: Key
    subject: Text
    reason: Text


class EngineeringDeclarations(Record):
    proposals: list[ProposedInterface] = Field(default_factory=list)
    capacities: list[PortCapacity] = Field(default_factory=list)
    source_classes: dict[Key, Literal["derived", "reference", "user_decision"]] = Field(
        default_factory=dict
    )
    requirements: list[SourceQuestion] = Field(default_factory=list)


class ImportedFacts(EngineeringDeclarations):
    pins: list[PinBinding] = Field(default_factory=list)
    bridges: list[Key] = Field(default_factory=list)
    net_intents: list[NetIntent] = Field(default_factory=list)


class ProjectV2(Project):
    schema_version: Literal["panodraw.project/v2"] = "panodraw.project/v2"
    migration: MigrationOrigin | None = None
    imported: ImportedFacts = Field(default_factory=ImportedFacts)
    declarations: EngineeringDeclarations = Field(
        default_factory=EngineeringDeclarations
    )
    symbols: SymbolSelections | None = None

    def reconciliation(self):
        return {
            "plan_sha256": self.migration.plan_sha256 if self.migration else None,
            "current": self.revision == 1 if self.migration else None,
            "unresolved": self.migration.unresolved if self.migration else [],
            "declared_only": self.migration.declared_only if self.migration else 0,
            "proposed_count": (self.migration.proposed if self.migration else 0)
            + len(self.declarations.proposals),
            "source_classes": self.imported.source_classes
            | self.declarations.source_classes,
            "open_questions": [
                q.model_dump(mode="json")
                for q in self.imported.requirements + self.declarations.requirements
            ],
            "pin_claims": len(self.imported.pins),
            "open_ports": [p.source_port for p in self.imported.pins if p.open],
            "source_net_intents": len(self.imported.net_intents),
            "qualification": "NOT_ASSESSED",
        }


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("DUPLICATE_JSON_KEY")
        result[key] = value
    return result


def _finite(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("NON_FINITE_JSON_NUMBER")
    return number


def parse_record(payload: bytes) -> dict:
    record = json.loads(
        payload, object_pairs_hook=_unique, parse_float=_finite, parse_constant=_finite
    )
    if not isinstance(record, dict):
        raise ValueError("OBJECT_REQUIRED")
    return record


def decode_project(payload: bytes) -> Project:
    version = parse_record(payload).get("schema_version", "panodraw.project/v1")
    if version == "panodraw.project/v1":
        return Project.model_validate_json(payload)
    if version == "panodraw.project/v2":
        return ProjectV2.model_validate_json(payload)
    raise ValueError("UNSUPPORTED_PROJECT_VERSION")
