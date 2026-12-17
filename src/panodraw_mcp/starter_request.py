"""Versioned, client-supplied inputs to a direct-on-line starter group."""

import hashlib
import json
from typing import Annotated, Literal

from pydantic import Field, PositiveInt, model_validator

from .briefs import questions
from .model import Digest, Key, Record, Text, index, required, unique

LocalId = Annotated[str, Field(pattern=r"^[a-zA-Z0-9]{1,16}$")]
Protection = Literal["fuse", "breaker"]
Supply = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class Branch(Record):
    id: LocalId
    title: Text
    number: PositiveInt
    protection: Protection
    control_protection: Protection


class DirectStart(Record):
    version: Literal["direct_start/v1"]
    id: LocalId
    intent_id: Key
    source: Key
    enclosure: Key
    field: Key
    power_supply_tag: Text
    control_supply_tag: Text
    power_v: Supply = Field(description="Three-phase AC voltage, line to line (V)")
    control_v: Supply = Field(description="DC control voltage (V)")
    branches: Annotated[list[Branch], Field(min_length=1)]

    @model_validator(mode="after")
    def identifiers(self):
        unique((b.id.casefold() for b in self.branches), "branch")
        unique((b.number for b in self.branches), "branch number")
        if self.power_supply_tag.casefold() == self.control_supply_tag.casefold():
            raise ValueError("DIRECT_START_DUPLICATE_SUPPLY_TAG")
        return self

    def decision(self, project):
        brief = required(
            {b.intent.id: b for b in project.briefs}, self.intent_id, "starter request"
        )
        if "direct_start" not in brief.intent.families:
            raise ValueError("DIRECT_START_INTENT_REQUIRED")
        source = required(index(project, "sources"), self.source, self.id)
        classes = project.imported.source_classes | project.declarations.source_classes
        if source.kind != "user_decision" or classes.get(self.source) == "derived":
            raise ValueError("DIRECT_START_DECISION_REQUIRED")
        intent = brief.intent.model_copy(update={"families": ["direct_start"]})
        missing = set(questions(intent)).intersection(brief.pending())
        if missing:
            raise ValueError("DIRECT_START_INPUT_NEEDED " + ",".join(sorted(missing)))
        return brief


class StarterRecord(Record):
    request: DirectStart
    decision_sha256: Digest
    coils: list[Key] = Field(min_length=1)

    def current(self, project) -> bool:
        return decision_digest(project, self.request) == self.decision_sha256


def decision_digest(project, request):
    brief = required(
        {b.intent.id: b for b in project.briefs}, request.intent_id, "starter request"
    )
    topics = questions(brief.intent.model_copy(update={"families": ["direct_start"]}))
    answers = {a.question: a for a in brief.answers if a.question in topics}
    sources = index(project, "sources")
    keys = {request.source, brief.intent.source, *(a.source for a in answers.values())}
    data = {
        "request": request.model_dump(mode="json"),
        "intent": brief.intent.model_dump(mode="json"),
        "answers": {q: a.model_dump(mode="json") for q, a in answers.items()},
        "sources": {
            k: required(sources, k, request.id).model_dump(mode="json") for k in keys
        },
    }
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
