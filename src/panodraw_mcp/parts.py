"""Reviewed manufacturer facts. Keep vendor artwork outside the package."""

from collections import Counter, defaultdict
from functools import cache
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, PositiveInt, StringConstraints, model_validator

from .evidence import check_document
from .model import Digest, Key, Record, Text
from .store import Workspace

SourceNote = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=400,
        pattern=r"^[^\x00-\x1f\x7f]+$",
    ),
]


class Document(Record):
    url: Text
    title: Text
    revision: Text
    sha256: Digest
    pages: PositiveInt
    rights: Literal["reference_only"]
    redistribution: Literal["unknown", "prohibited"]

    @model_validator(mode="after")
    def require_source(self):
        uri = urlsplit(self.url)
        if uri.scheme != "https" or not uri.hostname or uri.username is not None:
            raise ValueError("PART_SOURCE_URL")
        return self


class Citation(Record):
    page: PositiveInt
    printed: Text | None
    locator: SourceNote


class TerminalFact(Record):
    connector: Text
    pin: Text
    role: Text
    address: Text | None = None
    common_pin: Text | None = None
    function_group: Text | None = None
    evidence: Citation


class Part(Record):
    manufacturer: Text
    order_code: Text
    family: Key
    variant: Text
    assembly: tuple[Text, ...] = ()
    document: Document
    order: Citation
    variant_key: Citation
    scope: SourceNote
    complete: bool
    terminals: tuple[TerminalFact, ...] = Field(min_length=1)
    unknowns: tuple[Text, ...]

    @model_validator(mode="after")
    def check_scope(self):
        pins = {(t.connector, t.pin) for t in self.terminals}
        if len(pins) != len(self.terminals):
            raise ValueError("PART_DUPLICATE_TERMINAL")
        by_pin = {(t.connector, t.pin): t for t in self.terminals}
        for t in self.terminals:
            if t.common_pin is not None:
                ref = by_pin.get((t.connector, t.common_pin))
                if (
                    ref is None
                    or ref.role != t.role + "_common"
                    or ref.function_group != t.function_group
                ):
                    raise ValueError("PART_INVALID_COMMON")
        addresses = [t.address for t in self.terminals if t.address is not None]
        if len(set(addresses)) != len(addresses):
            raise ValueError("PART_DUPLICATE_ADDRESS")
        citations = (
            self.order,
            self.variant_key,
            *(t.evidence for t in self.terminals),
        )
        if any(item.page > self.document.pages for item in citations):
            raise ValueError("PART_PAGE_OUT_OF_RANGE")
        return self


class Parts(Record):
    schema_version: Literal["panodraw.parts/v1"]
    parts: tuple[Part, ...]

    @model_validator(mode="after")
    def distinct(self):
        keys = {(p.manufacturer, p.order_code, p.document.revision) for p in self.parts}
        if len(keys) != len(self.parts):
            raise ValueError("PART_DUPLICATE_EDITION")
        return self


@cache
def library() -> Parts:
    return Parts.model_validate_json(
        Path(__file__).with_name("parts.json").read_bytes()
    )


class PartRequest(Record):
    # Preserve the caller's exact identifiers, including a mismatched suffix.
    manufacturer: str = Field(min_length=1, max_length=160)
    order_code: str = Field(min_length=1, max_length=160)
    revision: str = Field(min_length=1, max_length=160)
    document_sha256: Digest


def search_parts(query: str) -> list[dict]:
    """Discover a document edition without disclosing unverified terminals."""
    return [
        {
            "manufacturer": p.manufacturer,
            "order_code": p.order_code,
            "family": p.family,
            "variant": p.variant,
            "complete": p.complete,
            "document": p.document.model_dump(mode="json"),
        }
        for p in library().parts
        if query.casefold()
        in f"{p.manufacturer} {p.order_code} {p.family} {p.variant}".casefold()
    ]


def resolve(workspace: Workspace, request: PartRequest) -> dict:
    """Resolve only reviewed editions whose local evidence bytes match now."""
    record = next(
        (
            p
            for p in library().parts
            if (p.manufacturer, p.order_code, p.document.revision)
            == (request.manufacturer, request.order_code, request.revision)
        ),
        None,
    )
    result = {"scope": "catalog_document", "project_changed": False}
    if record is None:
        return {**result, "status": "FAIL", "reason": "NO_EXACT_EDITION"}
    if record.document.sha256 != request.document_sha256:
        return {**result, "status": "FAIL", "reason": "EDITION_DIGEST_MISMATCH"}
    status, reason = check_document(workspace, record.document.sha256)
    result.update(status=status, reason=reason)
    if status == "PASS":
        result["part"] = record.model_dump(mode="json", exclude_none=True)
    return result


class Endpoint(Record):
    connector: str = Field(min_length=1, max_length=160)
    pin: str = Field(min_length=1, max_length=160)


class ProposedLink(Record):
    old: Endpoint
    new: Endpoint


class Replacement(Record):
    target: PartRequest
    links: list[ProposedLink] = Field(default_factory=list)


def compare_parts(
    workspace: Workspace, current: PartRequest, replacement: Replacement
) -> dict:
    """Report contradictions. Never infer a link or certify interchangeability."""
    result = {
        "scope": "documented_terminal_comparison",
        "project_changed": False,
        "replacement_approved": False,
    }
    records = []
    for side, request in (("old", current), ("new", replacement.target)):
        response = resolve(workspace, request)
        if response["status"] != "PASS":
            return {
                **result,
                "side": side,
                "status": response["status"],
                "reason": response["reason"],
            }
        records.append(response["part"])
    old, new = records

    def inventory(item):
        return {
            Endpoint(connector=t["connector"], pin=t["pin"]): t["role"]
            for t in item["terminals"]
        }

    a, b = inventory(old), inventory(new)
    issues = []
    if old["family"] != new["family"]:
        issues.append("FAMILY_MISMATCH")
    # A partial target says nothing about roles outside the cited pages.
    deficits = Counter(a.values()) - Counter(b.values()) if new["complete"] else {}
    if deficits:
        issues.append("ROLE_SHORTAGE")
    old_used = Counter(link.old for link in replacement.links)
    new_used = Counter(link.new for link in replacement.links)

    # A role-preserving proposal can still split a relay pole or a shared common.
    def groups(item):
        return {
            Endpoint(connector=t["connector"], pin=t["pin"]): t["function_group"]
            for t in item["terminals"]
            if t.get("function_group")
        }

    source_groups, target_groups = groups(old), groups(new)
    forward, backward = defaultdict(set), defaultdict(set)
    for link in replacement.links:
        source = source_groups.get(link.old)
        target = target_groups.get(link.new)
        if source and target:
            forward[source].add(target)
            backward[target].add(source)
    rows = []
    for link in replacement.links:
        x, y = a.get(link.old), b.get(link.new)
        defects = []
        if old_used[link.old] > 1 or new_used[link.new] > 1:
            defects.append("ENDPOINT_REUSED")
        for role, side, item in ((x, "OLD", old), (y, "NEW", new)):
            if role is None:
                defects.append(
                    side + ("_MISSING" if item["complete"] else "_UNVERIFIED")
                )
        if x and y and x != y:
            defects.append("ROLE_MISMATCH")
        if len(forward.get(source_groups.get(link.old), ())) > 1:
            defects.append("SPLIT_FUNCTION_GROUP")
        if len(backward.get(target_groups.get(link.new), ())) > 1:
            defects.append("MERGED_FUNCTION_GROUPS")
        rows.append(
            {
                **link.model_dump(mode="json"),
                "old_role": x,
                "new_role": y,
                "findings": defects,
            }
        )
        issues.extend(defects)
    unresolved = [k.model_dump() for k in a if k not in old_used]
    if unresolved:
        issues.append("UNMAPPED_TERMINALS")
    if not old["complete"] or not new["complete"]:
        issues.append("PARTIAL_DOCUMENTATION")
    incomplete = {
        "OLD_UNVERIFIED",
        "NEW_UNVERIFIED",
        "PARTIAL_DOCUMENTATION",
        "UNMAPPED_TERMINALS",
    }
    return {
        **result,
        "status": "FAIL"
        if set(issues) - incomplete
        else "NOT_RUN"
        if issues
        else "PASS",
        "limits": "Terminal roles only. Ratings, fit and wiring require independent review.",
        "findings": sorted(set(issues)),
        "role_shortage": dict(deficits),
        "unmapped": unresolved,
        "links": rows,
    }
