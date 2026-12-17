"""Persistent, manifest-bound independent review for local draft iterations."""

import json
import secrets
from typing import Annotated, Literal

import ezdxf
from pydantic import Field

from . import attestation as auth
from .model import Digest, Key, Record, Text
from .output import APPID, LAYERS, segment, verify
from .store import Workspace, atomic_write, digest, json_bytes, slug
from .validation import validation_report


class ViewEvidence(Record):
    profile: Literal["TECHNICAL"]
    page: Annotated[int, Field(ge=1)]
    pdf_sha256: Digest
    dxf_sha256: Digest
    png_sha256: Digest | None = None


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
    coverage: Literal["all_sheets"] = "all_sheets"


class ArchitectureReview(Record):
    previous_manifest_sha256: Digest
    finding_ids: list[Key] = Field(min_length=1)
    root_cause: Text
    design_change: Text
    verification: Text


class Candidate(Record):
    build_id: Key
    manifest_sha256: Digest
    designer: Text
    architecture: ArchitectureReview | None = None


class Decision(Record):
    manifest_sha256: Digest
    reviewer: Text
    verdict: Literal["RED", "ACCEPT"]
    findings: list[Finding] = Field(default_factory=list)
    retests: list[Retest] = Field(default_factory=list)
    opened: list[ViewEvidence]
    attestation: auth.Invocation | None = None


def _evidence(manifest: dict, item: ViewEvidence) -> None:
    artifacts = manifest["artifacts"]
    if (
        artifacts.get(f"{item.profile}/drawing.pdf") != item.pdf_sha256
        or artifacts.get(f"{item.profile}/sheet-{item.page:04}.dxf") != item.dxf_sha256
    ):
        raise ValueError("REVIEW_EVIDENCE_DOES_NOT_MATCH_MANIFEST")


def _wire_geometry(
    workspace: Workspace, challenge: dict, evidence: ViewEvidence, wire_ids: list[str]
) -> str:
    folder = workspace.build_path(challenge["project_id"], challenge["build_id"])
    path = folder / evidence.profile / f"sheet-{evidence.page:04}.dxf"
    wires = {wire: [] for wire in wire_ids}
    for entity in ezdxf.readfile(path).modelspace():
        if entity.dxf.layer not in (LAYERS["wire"], LAYERS["link"]):
            continue
        wire = entity.get_xdata(APPID)[0].value
        if wire in wires:
            a, b = sorted((tuple(entity.dxf.start), tuple(entity.dxf.end)))
            wires[wire].append(segment(a, b))
    if not wires or not all(wires.values()):
        raise ValueError("FINDING_REQUIRES_WIRES_ON_REVIEWED_SHEET")
    return _hash({wire: sorted(parts) for wire, parts in wires.items()})


def _geometry(manifest: dict, evidence: ViewEvidence) -> str:
    return manifest["profiles"][evidence.profile]["sheet_geometry_sha256"][
        evidence.page - 1
    ]


SCHEMA = "panodraw.review/v2"
LIMITS = dict(
    scope="automated_review_draft",
    engineering_approval=False,
    construction_release=False,
    conformity="NOT_ASSESSED",
)


def _hash(data) -> str:
    return digest(json_bytes(data))


def _checked(workspace: Workspace, pid: str, candidate: Candidate):
    verified = verify(workspace, pid, candidate.build_id)
    if (
        verified["manifest_sha256"] != candidate.manifest_sha256
        or not verified["current"]
    ):
        raise ValueError("REVIEW_REQUIRES_CURRENT_EXACT_MANIFEST")
    folder = workspace.build_path(pid, candidate.build_id)
    manifest = json.loads((folder / "manifest.json").read_bytes())
    model, sha = workspace.read(pid)
    if verified["model_sha256"] != sha:
        raise ValueError("STALE_MODEL")
    report = validation_report(model, sha, "all", verified, workspace=workspace)
    rules = {x["code"]: x for x in report["rules"]}
    blockers = sorted(k for k, v in rules.items() if v["status"] == "FAIL")
    for code in ("NET_CONTINUITY", "DRAWING_READBACK", "DOCUMENT_IDENTIFICATION"):
        if rules.get(code, {}).get("status") != "PASS" and code not in blockers:
            blockers.append(code)
    for code in (
        "CONTACT_PHASE_UNRESOLVED",
        "POWER_DATA_INCOMPLETE",
        "SOURCE_RECONCILIATION",
        "PORT_CAPACITY",
        "SOURCE_PIN_BINDINGS",
        "MOTOR_TOPOLOGY_UNASSESSED",
    ):
        if code in rules and rules[code]["status"] == "NOT_RUN":
            blockers.append(code)
    if not model.sources or any(s.kind == "synthetic" for s in model.sources):
        blockers.append("SOURCE_REVIEW_REQUIRED")
    summary = dict(
        status=report["status"],
        failed={
            k: len(v["objects"]) for k, v in rules.items() if v["status"] == "FAIL"
        },
        not_run=sorted(k for k, v in rules.items() if v["status"] == "NOT_RUN"),
        mandatory_blockers=sorted(set(blockers)),
        sha256=_hash(report),
    )
    binding = dict(
        **candidate.model_dump(mode="json", exclude_none=True),
        project_id=pid,
        model_sha256=sha,
        design_sha256=_hash(
            model.model_dump(mode="json", exclude={"revision", "parent"})
        ),
        engine_sha256=_hash(manifest["engine"]),
        validation=summary,
        scene_sha256={v: x["scene_sha256"] for v, x in manifest["profiles"].items()},
        sheets=manifest["profiles"]["TECHNICAL"]["pages"],
    )
    return binding, manifest


def _challenge(state: dict, binding: dict, nonce: str, issued: str) -> dict:
    return {
        "schema": SCHEMA,
        "scope": LIMITS["scope"],
        "nonce": nonce,
        "issued_utc": issued,
        "goal": state["goal"],
        "history_sha256": _hash(state),
        "required_checks": {k: list(v) for k, v in auth.TOPICS.items()},
        **binding,
    }


def _recheck(workspace, pid, state):
    current = state["rounds"][-1]
    challenge = current["challenge"]
    candidate = Candidate.model_validate(
        {k: challenge[k] for k in Candidate.model_fields if k in challenge}
    )
    binding, manifest = _checked(workspace, pid, candidate)
    prior = {**state, "rounds": state["rounds"][:-1], "open_findings": current["needs"]}
    _check_iteration(prior, candidate)
    if challenge != _challenge(
        prior, binding, challenge["nonce"], challenge["issued_utc"]
    ):
        raise ValueError("REVIEW_CHALLENGE_MISMATCH")
    return manifest


def _retests(workspace, challenge, manifest, needs, decision):
    retests = {x.finding_id: x for x in decision.retests}
    if len(retests) != len(decision.retests) or retests.keys() - needs.keys():
        raise ValueError("INVALID_REVIEW_RETEST_IDS")
    if decision.verdict == "ACCEPT" and (
        decision.findings
        or set(retests) != set(needs)
        or any(r.result != "PASS" for r in retests.values())
    ):
        raise ValueError("REVIEW_HAS_OPEN_FINDINGS")
    for key, retest in retests.items():
        prior = needs[key]
        if retest.result != "PASS" or not prior["geometry_required"]:
            continue
        profile = prior["evidence"]["profile"]
        if retest.evidence.profile != profile:
            raise ValueError("RETEST_REQUIRES_ORIGINAL_PROFILE")
        routed = _wire_geometry(
            workspace, challenge, retest.evidence, prior["wire_ids"]
        )
        if prior["geometry_sha256"] in manifest["profiles"][profile][
            "sheet_geometry_sha256"
        ] or routed == prior.get("wire_geometry_sha256"):
            raise ValueError("RETEST_NEEDS_CHANGED_GEOMETRY")


def _check_decision(workspace, current, manifest, decision, key):
    challenge = current["challenge"]
    if decision.manifest_sha256 != challenge["manifest_sha256"]:
        raise ValueError("REVIEW_CANDIDATE_NOT_PENDING")
    if auth.identity(decision.reviewer) == auth.identity(challenge["designer"]):
        raise ValueError("INDEPENDENT_REVIEWER_REQUIRED")
    opened = {item.page: item for item in decision.opened}
    if not opened or len(opened) != len(decision.opened):
        raise ValueError("REVIEW_REQUIRES_UNIQUE_PAGES")
    if decision.verdict == "ACCEPT" and set(opened) != set(
        range(1, challenge["sheets"] + 1)
    ):
        raise ValueError("REVIEW_REQUIRES_EVERY_PDF_DXF_SHEET")
    for item in decision.opened:
        _evidence(manifest, item)
    for item in [*decision.retests, *decision.findings]:
        if opened.get(item.evidence.page) != item.evidence:
            raise ValueError("REVIEW_PAGE_NOT_OPENED")
    _retests(workspace, challenge, manifest, current["needs"], decision)
    proof = decision.attestation
    if not proof:
        if decision.verdict == "RED":
            return  # An unsigned objection can only block or add findings.
        raise ValueError("REVIEW_ATTESTATION_REQUIRED")
    if not key:
        raise ValueError("TRUST_ROOT_UNAVAILABLE")
    body = decision.model_dump(mode="json", exclude={"attestation"})
    auth.verify_run(proof, body, challenge, key)
    auth.verify_pages(workspace, challenge, proof, decision.opened)
    if decision.verdict == "ACCEPT" and challenge["validation"]["mandatory_blockers"]:
        raise ValueError("REVIEW_MANDATORY_CHECKS_FAILED")


def _check_votes(workspace, state, manifest, votes, key):
    current = state["rounds"][-1]
    if not 1 <= len(votes) <= 2:
        raise ValueError("REVIEW_INVALID_QUORUM")
    for vote in votes:
        _check_decision(workspace, current, manifest, vote, key)
        if vote.attestation:
            previous = [r for g in state["prior_goals"] for r in g["rounds"]]
            for earlier in previous + state["rounds"][:-1]:
                for old in earlier["votes"]:
                    if old.get("attestation") and any(
                        auth.identity(getattr(vote.attestation, field))
                        == auth.identity(old["attestation"][field])
                        for field in ("invocation_id", "receipt_id")
                    ):
                        raise ValueError("REVIEW_INVOCATION_ALREADY_USED")
    if len(votes) == 2:
        first, second = votes
        if first.verdict != "ACCEPT":
            raise ValueError("REVIEW_CANDIDATE_NOT_PENDING")
        if auth.identity(first.reviewer) == auth.identity(second.reviewer):
            raise ValueError("INDEPENDENT_REVIEWER_REQUIRED")
        if second.attestation:
            auth.independent(first.attestation, second.attestation)


def _record_red(workspace, state, manifest, decision):
    current = state["rounds"][-1]
    challenge = current["challenge"]
    outstanding = state["open_findings"]
    for finding in decision.findings:
        if finding.id in outstanding:
            raise ValueError("DUPLICATE_OPEN_FINDING")
        wire_geometry = (
            _wire_geometry(workspace, challenge, finding.evidence, finding.wire_ids)
            if finding.geometry_required
            else None
        )
        outstanding[finding.id] = {
            **finding.model_dump(mode="json"),
            "manifest_sha256": decision.manifest_sha256,
            "geometry_sha256": _geometry(manifest, finding.evidence),
            "wire_geometry_sha256": wire_geometry,
        }
    if not outstanding:
        raise ValueError("RED_REQUIRES_OPEN_FINDING")
    current["outcome"] = "RED"


def _rejections(state):
    return [r for r in state["rounds"] if r["outcome"] == "RED"]


def _check_iteration(state, candidate):
    rejected = _rejections(state)
    if len(rejected) >= 5:
        raise ValueError("REVIEW_OWNER_ESCALATION_REQUIRED")
    report = candidate.architecture
    if len(rejected) < 3:
        if report is not None:
            raise ValueError("REVIEW_ARCHITECTURE_NOT_DUE")
        return
    if not report:
        raise ValueError("REVIEW_ARCHITECTURE_REQUIRED")
    if report.previous_manifest_sha256 != rejected[-1]["challenge"][
        "manifest_sha256"
    ] or sorted(report.finding_ids) != sorted(state["open_findings"]):
        raise ValueError("REVIEW_ARCHITECTURE_SCOPE_MISMATCH")


def _submit(workspace, pid, state, candidate, model_sha):
    _check_iteration(state, candidate)
    rounds = state["rounds"]
    if rounds:
        current = rounds[-1]
        if current["outcome"] == "ACCEPT":
            raise ValueError("REVIEW_GOAL_ALREADY_ACCEPTED")
        if current["outcome"] == "PENDING":
            if current["challenge"]["model_sha256"] == model_sha:
                raise ValueError("REVIEW_CANDIDATE_ALREADY_PENDING")
            current["outcome"] = "STALE"
    binding, _ = _checked(workspace, pid, candidate)
    if any(
        r["challenge"]["manifest_sha256"] == candidate.manifest_sha256 for r in rounds
    ):
        raise ValueError("REVIEW_REQUIRES_NEW_CANDIDATE")
    requires_geometry = any(
        x["geometry_required"] for x in state["open_findings"].values()
    )
    for earlier in rounds:
        old = earlier["challenge"]
        if old["scene_sha256"] == binding["scene_sha256"] and (
            requires_geometry or old["design_sha256"] == binding["design_sha256"]
        ):
            raise ValueError("REVIEW_REQUIRES_CHANGED_DRAWING")
    rounds.append(
        dict(
            challenge=_challenge(state, binding, secrets.token_hex(32), auth.utc_now()),
            needs=state["open_findings"].copy(),
            votes=[],
            outcome="PENDING",
        )
    )


def _decide(workspace, pid, state, decision):
    if not state["rounds"]:
        raise ValueError("REVIEW_CANDIDATE_REQUIRED")
    current = state["rounds"][-1]
    if current["outcome"] != "PENDING" or state["open_findings"] != current["needs"]:
        raise ValueError("REVIEW_CANDIDATE_NOT_PENDING")
    manifest = _recheck(workspace, pid, state)
    votes = [Decision.model_validate(v) for v in current["votes"]] + [decision]
    key = auth.authority_key() if any(d.attestation for d in votes) else None
    _check_votes(workspace, state, manifest, votes, key)
    if decision.verdict == "RED":
        _record_red(workspace, state, manifest, decision)
    elif len(votes) == 2:
        current["outcome"] = "ACCEPT"
        state["open_findings"] = {}
    current["votes"].append(decision.model_dump(mode="json"))


def _status(workspace, pid, state, sha):
    result = {
        **LIMITS,
        "goal": state["goal"],
        "open_findings": state["open_findings"],
        "state_sha256": _hash(state),
        "prior_goals": [r["goal"]["id"] for r in state["prior_goals"]],
        "legacy_sha256": state.get("legacy_sha256"),
        "round_count": len(state["rounds"]),
        "rejection_count": len(_rejections(state)),
    }
    if not state["rounds"]:
        return dict(
            **result,
            status="AWAITING_CANDIDATE",
            next_action="Verify and submit a current build.",
        )
    current = state["rounds"][-1]
    challenge = current["challenge"]
    result.update(
        challenge=challenge,
        challenge_sha256=_hash(challenge),
        manifest_sha256=challenge["manifest_sha256"],
        validate_all=challenge["validation"],
    )
    if current["outcome"] == "RED":
        if result["rejection_count"] >= 5:
            return dict(
                **result,
                status="OWNER_DECISION_REQUIRED",
                next_action="Stop automatic iterations. Escalate the five rejections and unresolved findings to the owner.",
            )
        if result["rejection_count"] >= 3:
            return dict(
                **result,
                status="ARCHITECTURE_REVIEW_REQUIRED",
                next_action="Review the root cause. Bind candidate.architecture to this rejected manifest and every open finding before resubmission.",
            )
        return dict(
            **result,
            status="REQUIRES_REVISION",
            next_action="Revise the source, submit a changed build and retest every open finding.",
        )
    if challenge["model_sha256"] != sha:
        return dict(
            **result,
            status="STALE",
            next_action=(
                "Start a distinct goal for the revised model."
                if current["outcome"] == "ACCEPT"
                else "Submit a new candidate for the revised model."
            ),
        )
    try:
        key = auth.authority_key()
    except ValueError as exc:
        return dict(
            **result,
            status="PENDING",
            reason=str(exc),
            next_action="Have the operator check the external review trust root.",
        )
    reason = "TRUST_ROOT_UNAVAILABLE" if not key else "INDEPENDENT_INVOCATIONS_REQUIRED"
    if current["votes"] or current["outcome"] == "ACCEPT":
        try:
            manifest = _recheck(workspace, pid, state)
            votes = [Decision.model_validate(d) for d in current["votes"]]
            _check_votes(workspace, state, manifest, votes, key)
            if (
                current["outcome"] == "ACCEPT"
                and len(votes) == 2
                and all(d.verdict == "ACCEPT" for d in votes)
                and not state["open_findings"]
            ):
                return dict(
                    **result,
                    status="ACCEPTED_REVIEW_DRAFT",
                    next_action="Automated draft review only. No engineering approval.",
                    receipt_sha256=[_hash(d) for d in current["votes"]],
                )
        except (ValueError, OSError, KeyError, IndexError, TypeError) as exc:
            reason = (
                "TRUST_ROOT_UNAVAILABLE" if not key else "REVIEW_REVALIDATION_FAILED"
            )
            result["error"] = str(exc)[:160]
    return dict(
        **result,
        status="PENDING",
        reason=reason,
        next_action="Resolve mandatory blockers and obtain both signed reviews of this challenge.",
    )


def _legacy(old):
    return {
        **LIMITS,
        "status": "LEGACY_UNVERIFIED",
        "goal": old.get("goal"),
        "state_sha256": _hash(old),
        "open_findings": old.get("open_findings", {}),
        "next_action": "Preserve the legacy record and start a new signed review.",
    }


def _load(workspace, pid):
    path = workspace.inside("projects", slug(pid), "review-v2.json")
    if path.is_file():
        state = json.loads(path.read_bytes())
        if state.get("schema") != SCHEMA:
            raise ValueError("UNKNOWN_REVIEW_SCHEMA")
        return path, state, None
    legacy = workspace.inside("projects", pid, "review.json")
    return path, None, json.loads(legacy.read_bytes()) if legacy.is_file() else None


def _read(workspace, pid, sha, state, old):
    if state is not None:
        return _status(workspace, pid, state, sha)
    if old is not None:
        return _legacy(old)
    return {**LIMITS, "status": "NOT_STARTED"}


def review_summary(workspace: Workspace, project_id: str, model_sha: str) -> dict:
    _, state, old = _load(workspace, project_id)
    result = _read(workspace, project_id, model_sha, state, old)
    return {
        **{
            k: v
            for k, v in result.items()
            if k not in {"challenge", "open_findings", "prior_goals"}
        },
        "open_findings": sorted(result.get("open_findings", {})),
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
    if {k for k, v in fields.items() if v is not None} != needed[operation]:
        raise ValueError("INVALID_REVIEW_OPERATION_FIELDS")
    with workspace.lock():
        _, sha = workspace.read(project_id)
        path, state, old = _load(workspace, project_id)
        if operation == "status":
            return _read(workspace, project_id, sha, state, old)
        if not state and operation != "start":
            raise ValueError("REVIEW_GOAL_REQUIRED")
        previous = state if state is not None else old
        if expected_state_sha256 != (_hash(previous) if previous is not None else None):
            raise ValueError("STALE_REVIEW_STATE")
        if operation == "start":
            prior = []
            legacy_sha = _hash(old) if old is not None else None
            if state:
                if (
                    not state["rounds"]
                    or state["rounds"][-1]["outcome"] != "ACCEPT"
                    or state["open_findings"]
                ):
                    raise ValueError("REVIEW_GOAL_IS_STILL_OPEN")
                status = _status(workspace, project_id, state, sha)
                if status["status"] not in {"ACCEPTED_REVIEW_DRAFT", "STALE"}:
                    raise ValueError("REVIEW_GOAL_IS_STILL_OPEN")
                prior = [
                    *state["prior_goals"],
                    {"goal": state["goal"], "rounds": state["rounds"]},
                ]
                if any(g["goal"]["id"] == goal.id for g in prior):
                    raise ValueError("REVIEW_GOAL_ID_ALREADY_USED")
                legacy_sha = state["legacy_sha256"]
            state = {
                "schema": SCHEMA,
                "goal": goal.model_dump(mode="json"),
                "prior_goals": prior,
                "legacy_sha256": legacy_sha,
                "rounds": [],
                "open_findings": old.get("open_findings", {}) if old else {},
            }
        elif operation == "submit":
            _submit(workspace, project_id, state, candidate, sha)
        else:
            _decide(workspace, project_id, state, decision)
        result = _status(workspace, project_id, state, sha)
        atomic_write(path, json_bytes(state))
        return result
