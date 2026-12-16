"""Shared assessment for the validate tool and the signed review challenge."""

from .engineering import check, rollup
from .iec import assess
from .model import Project


def validation_report(p: Project, sha: str, scope: str, readback: dict | None) -> dict:
    report = check(p, scope, readback)
    if scope in {"all", "iec"}:
        standards = assess(p, readback)
        if scope == "iec":
            report = standards
        else:
            report["rules"].extend(standards["rules"])
            report["status"] = rollup(report["rules"])
            report["conformity"] = standards["conformity"]
    if readback:
        report.update(
            build_id=readback["build_id"], manifest_sha256=readback["manifest_sha256"]
        )
    if scope in {"all", "drawing"}:
        report["artifact_verified"] = readback is not None
    return {**report, "model_sha256": sha}
