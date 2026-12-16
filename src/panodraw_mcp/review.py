"""Persistent, manifest-bound independent review for local draft iterations."""

import json
from typing import Annotated, Literal

import ezdxf
from pydantic import Field

from .model import Digest, Key, Record, Text
from .output import APPID, LAYERS, verify
from .store import Workspace, atomic_write, digest, json_bytes, slug


class ViewEvidence(Record):
    profile: Literal["TECHNICAL", "SIMPLE"]
    page: Annotated[int, Field(ge=1)]
    pdf_sha256: Digest
    dxf_sha256: Digest


class Finding(Record):
    id: Key
    severity: Literal["major", "blocker"]
    description: Text
    acceptance: Text
    geometry_required: bool = True
    wire_ids: list[Key] = Field(default_factory=list)
    evidence: ViewEvidence


class Retest(Record):
    finding_id: Key
    result: Literal["PASS", "FAIL"]
    notes: Text
    evidence: ViewEvidence


class ReviewGoal(Record):
    id: Key
    objective: Text
    coverage: Literal["findings", "all_sheets"] = "findings"


class Candidate(Record):
    build_id: Key
    manifest_sha256: Digest
    designer: Text


class Decision(Record):
    manifest_sha256: Digest
    reviewer: Text
    verdict: Literal["RED", "ACCEPT"]
    findings: list[Finding] = Field(default_factory=list)
    retests: list[Retest] = Field(default_factory=list)
    opened: list[ViewEvidence]


def _evidence(manifest: dict, item: ViewEvidence) -> None:
    artifacts = manifest["artifacts"]
    if (
        artifacts.get(f"{item.profile}/drawing.pdf") != item.pdf_sha256
        or artifacts.get(f"{item.profile}/sheet-{item.page:04}.dxf") != item.dxf_sha256
    ):
        raise ValueError("REVIEW_EVIDENCE_DOES_NOT_MATCH_MANIFEST")


def _wire_ids(
    workspace: Workspace, project_id: str, build: str, evidence: ViewEvidence
) -> set[str]:
    folder = workspace.build_path(project_id, build)
    path = folder / evidence.profile / f"sheet-{evidence.page:04}.dxf"
    return {
        entity.get_xdata(APPID)[0].value
        for entity in ezdxf.readfile(path).modelspace()
        if entity.dxf.layer in (LAYERS["wire"], LAYERS["link"])
    }


def _geometry(manifest: dict, evidence: ViewEvidence) -> str:
    return manifest["profiles"][evidence.profile]["sheet_geometry_sha256"][
        evidence.page - 1
    ]


def _status(state: dict, model_sha256: str) -> dict:
    current = state["rounds"][-1] if state["rounds"] else None
    if state["open_findings"] and (
        not current
        or current["decision"] is not None
        or current["model_sha256"] != model_sha256
    ):
        status = "REQUIRES_REVISION"
    elif not current or current["model_sha256"] != model_sha256:
        status = "AWAITING_CANDIDATE"
    elif current["decision"] is None:
        status = "AWAITING_INDEPENDENT_REVIEW"
    else:
        status = "ACCEPTED_REVIEW_DRAFT"
    return {
        **state,
        "status": status,
        "construction_release": False,
        "state_sha256": digest(json_bytes(state)),
        "next_action": {
            "REQUIRES_REVISION": "Revise each open finding and submit a new verified manifest.",
            "AWAITING_CANDIDATE": "Build, verify and submit a draft for the current model.",
            "AWAITING_INDEPENDENT_REVIEW": "Open the actual PDF and DXF and record independent retests.",
            "ACCEPTED_REVIEW_DRAFT": "The current manifest passed this local review goal.",
        }[status],
    }


def review_summary(workspace: Workspace, project_id: str, model_sha: str) -> dict:
    path = workspace.inside("projects", slug(project_id), "review.json")
    if not path.is_file():
        return {"status": "NOT_STARTED"}
    state = _status(json.loads(path.read_bytes()), model_sha)
    last = state["rounds"][-1] if state["rounds"] else {}
    return {
        "status": state["status"],
        "goal": state["goal"],
        "open_findings": sorted(state["open_findings"]),
        "manifest_sha256": last.get("manifest_sha256"),
        "next_action": state["next_action"],
    }


def review(
    workspace: Workspace,
    project_id: str,
    operation: Literal["status", "start", "submit", "decide"],
    goal: ReviewGoal | None,
    candidate: Candidate | None,
    decision: Decision | None,
    expected_state_sha256: str | None,
) -> dict:
    fields = {"goal": goal, "candidate": candidate, "decision": decision}
    needed = {
        "status": set(),
        "start": {"goal"},
        "submit": {"candidate"},
        "decide": {"decision"},
    }
    if {key for key, value in fields.items() if value is not None} != needed[operation]:
        raise ValueError("INVALID_REVIEW_OPERATION_FIELDS")
    with workspace.lock():
        _, current_model = workspace.read(project_id)
        path = workspace.inside("projects", slug(project_id), "review.json")
        if operation == "start":
            previous = []
            if path.exists():
                old = json.loads(path.read_bytes())
                if expected_state_sha256 != digest(json_bytes(old)):
                    raise ValueError("STALE_REVIEW_STATE")
                rounds = old["rounds"]
                if (
                    old["open_findings"]
                    or not rounds
                    or not rounds[-1]["decision"]
                    or rounds[-1]["decision"]["verdict"] != "ACCEPT"
                ):
                    raise ValueError("REVIEW_GOAL_IS_STILL_OPEN")
                previous = [
                    *old.get("prior_goals", []),
                    {"goal": old["goal"], "rounds": rounds},
                ]
                if any(item["goal"]["id"] == goal.id for item in previous):
                    raise ValueError("REVIEW_GOAL_ID_ALREADY_USED")
            elif expected_state_sha256 is not None:
                raise ValueError("STALE_REVIEW_STATE")
            state = {
                "goal": goal.model_dump(mode="json"),
                "prior_goals": previous,
                "rounds": [],
                "open_findings": {},
            }
        elif not path.exists():
            if operation == "status":
                return {"status": "NOT_STARTED", "construction_release": False}
            raise ValueError("REVIEW_GOAL_REQUIRED")
        else:
            state = json.loads(path.read_bytes())
            if operation == "status":
                return _status(state, current_model)
            if expected_state_sha256 != digest(json_bytes(state)):
                raise ValueError("STALE_REVIEW_STATE")
            if operation == "submit":
                _submit(workspace, project_id, state, candidate)
            else:
                _decide(workspace, project_id, state, decision)
        atomic_write(path, json_bytes(state))
        return _status(state, current_model)


def _checked(workspace: Workspace, project_id: str, build: str, expected: str):
    result = verify(workspace, project_id, build)
    if result["manifest_sha256"] != expected or not result["current"]:
        raise ValueError("REVIEW_REQUIRES_CURRENT_EXACT_MANIFEST")
    folder = workspace.build_path(project_id, build)
    return result, json.loads((folder / "manifest.json").read_bytes())


def _submit(
    workspace: Workspace, project_id: str, state: dict, candidate: Candidate
) -> None:
    result, manifest = _checked(
        workspace, project_id, candidate.build_id, candidate.manifest_sha256
    )
    if any(r["manifest_sha256"] == candidate.manifest_sha256 for r in state["rounds"]):
        raise ValueError("REVIEW_REQUIRES_NEW_CANDIDATE")
    proposed = {
        view: info["scene_sha256"] for view, info in manifest["profiles"].items()
    }
    if any(proposed == r.get("scene_sha256") for r in state["rounds"]):
        raise ValueError("REVIEW_REQUIRES_CHANGED_DRAWING")
    state["rounds"].append(
        {
            **candidate.model_dump(mode="json"),
            "model_sha256": result["model_sha256"],
            "scene_sha256": proposed,
            "decision": None,
        }
    )


def _decide(
    workspace: Workspace, project_id: str, state: dict, decision: Decision
) -> None:
    if not state["rounds"]:
        raise ValueError("REVIEW_CANDIDATE_REQUIRED")
    candidate = state["rounds"][-1]
    if (
        candidate["decision"] is not None
        or candidate["manifest_sha256"] != decision.manifest_sha256
    ):
        raise ValueError("REVIEW_CANDIDATE_NOT_PENDING")
    if decision.reviewer.casefold() == candidate["designer"].casefold():
        raise ValueError("INDEPENDENT_REVIEWER_REQUIRED")
    _, manifest = _checked(
        workspace, project_id, candidate["build_id"], decision.manifest_sha256
    )
    opened = {(item.profile, item.page) for item in decision.opened}
    if {view for view, _ in opened} != {"TECHNICAL", "SIMPLE"}:
        raise ValueError("REVIEW_REQUIRES_BOTH_PDF_DXF_PROFILES")
    if decision.verdict == "ACCEPT" and state["goal"].get("coverage") == "all_sheets":
        expected = {
            (view, page)
            for view, profile in manifest["profiles"].items()
            for page in range(1, profile["pages"] + 1)
        }
        if opened != expected:
            raise ValueError("REVIEW_REQUIRES_EVERY_PDF_DXF_SHEET")
    for item in [
        *decision.opened,
        *(f.evidence for f in decision.findings),
        *(r.evidence for r in decision.retests),
    ]:
        _evidence(manifest, item)
        if (item.profile, item.page) not in opened:
            raise ValueError("REVIEW_PAGE_NOT_OPENED")

    outstanding = state["open_findings"]
    retests = {r.finding_id: r for r in decision.retests}
    if len(retests) != len(decision.retests) or retests.keys() - outstanding.keys():
        raise ValueError("INVALID_REVIEW_RETEST_IDS")
    for finding_id, retest in retests.items():
        if retest.result == "PASS":
            finding = outstanding[finding_id]
            if finding["geometry_required"]:
                view = finding["evidence"]["profile"]
                if retest.evidence.profile != view:
                    raise ValueError("RETEST_REQUIRES_ORIGINAL_PROFILE")
                if not set(finding["wire_ids"]) <= _wire_ids(
                    workspace, project_id, candidate["build_id"], retest.evidence
                ):
                    raise ValueError("RETEST_DOES_NOT_COVER_FINDING_WIRES")
                if (
                    finding["geometry_sha256"]
                    in manifest["profiles"][view]["sheet_geometry_sha256"]
                ):
                    raise ValueError("RETEST_NEEDS_CHANGED_GEOMETRY")
            del outstanding[finding_id]
    for finding in decision.findings:
        if finding.id in outstanding or finding.id in retests:
            raise ValueError("DUPLICATE_OPEN_FINDING")
        if finding.geometry_required and (
            not finding.wire_ids
            or not set(finding.wire_ids)
            <= _wire_ids(workspace, project_id, candidate["build_id"], finding.evidence)
        ):
            raise ValueError("FINDING_REQUIRES_WIRES_ON_REVIEWED_SHEET")
        outstanding[finding.id] = {
            **finding.model_dump(mode="json"),
            "manifest_sha256": decision.manifest_sha256,
            "geometry_sha256": _geometry(manifest, finding.evidence),
        }
    if decision.verdict == "ACCEPT" and (outstanding or decision.findings):
        raise ValueError("REVIEW_HAS_OPEN_FINDINGS")
    if decision.verdict == "RED" and not outstanding:
        raise ValueError("RED_REQUIRES_OPEN_FINDING")
    candidate["decision"] = decision.model_dump(mode="json")
