import ezdxf
import pytest

from panodraw_mcp.output import APPID, LAYERS, conductor_paths
from panodraw_mcp.scene import Page, Stroke
from panodraw_mcp.service import Panodraw


def evidence(build, profile):
    return dict(
        profile=profile,
        page=1,
        pdf_sha256=build["artifacts"][f"{profile}/drawing.pdf"],
        dxf_sha256=build["artifacts"][f"{profile}/sheet-0001.dxf"],
    )


def test_review_survives_red_and_retests_the_exact_artifacts(active):
    service, cli, project = active
    project_id = project["id"]

    def call(tool, **payload):
        return cli(tool, project_id=project_id, **payload)

    def build(name, model_sha):
        rendered = call(
            "drawing", operation="build", build_id=name, expected_sha256=model_sha
        )
        verified = call("verify", build_id=name)
        assert verified["status"] == "PASS"
        return rendered, verified["manifest_sha256"]

    def submit(name, manifest, state):
        return call(
            "review",
            operation="submit",
            expected_state_sha256=state["state_sha256"],
            candidate=dict(
                build_id=name, manifest_sha256=manifest, designer="layout-agent"
            ),
        )

    def decide(state, manifest, opened, verdict, reviewer="peer", **details):
        return call(
            "review",
            operation="decide",
            expected_state_sha256=state["state_sha256"],
            decision=dict(
                manifest_sha256=manifest,
                reviewer=reviewer,
                opened=opened,
                verdict=verdict,
                **details,
            ),
        )

    def both(rendered):
        return [evidence(rendered, view) for view in ("TECHNICAL", "SIMPLE")]

    sha = project["model_sha256"]
    baseline, base_manifest = build("baseline", sha)
    goal = call(
        "review",
        operation="start",
        goal=dict(id="power-review", objective="Review the power sheet"),
    )
    pending = submit("baseline", base_manifest, goal)
    dxf = (
        service.workspace.build_path(project_id, "baseline")
        / "TECHNICAL/sheet-0001.dxf"
    )
    wire = next(
        entity.get_xdata(APPID)[0].value
        for entity in ezdxf.readfile(dxf).modelspace()
        if entity.dxf.layer == LAYERS["wire"]
    )
    findings = [
        dict(
            id="geometry",
            severity="major",
            description="Symbol geometry missing",
            acceptance="Visible geometry for device",
            wire_ids=[wire],
            evidence=evidence(baseline, "TECHNICAL"),
        ),
        dict(
            id="label",
            severity="major",
            description="Function title ambiguous",
            acceptance="Correct title",
            evidence=evidence(baseline, "TECHNICAL"),
            geometry_required=False,
        ),
    ]
    with pytest.raises(ValueError, match="INDEPENDENT_REVIEWER_REQUIRED"):
        decide(
            pending,
            base_manifest,
            both(baseline),
            "RED",
            reviewer="layout-agent",
            findings=findings,
        )
    rejected = decide(pending, base_manifest, both(baseline), "RED", findings=findings)
    reopened = Panodraw(service.workspace)
    assert reopened.review(project_id)["status"] == "REQUIRES_REVISION"
    assert (
        reopened.verify(project_id, "baseline")["review"]["status"]
        == "REQUIRES_REVISION"
    )
    with pytest.raises(ValueError, match="REVIEW_REQUIRES_NEW_CANDIDATE"):
        submit("baseline", base_manifest, rejected)

    model, _ = service.workspace.read(project_id)
    function = next(f for f in model.functions if f.id == "incoming")
    edited = call(
        "design",
        expected_sha256=sha,
        commands=[
            dict(
                op="upsert",
                table="functions",
                record={**function.model_dump(), "title": "Incoming three phases"},
            ),
        ],
    )
    newer, new_manifest = build("label-only", edited["model_sha256"])
    candidate = submit("label-only", new_manifest, rejected)
    opened = both(newer)
    retests = [
        dict(
            finding_id="label",
            result="PASS",
            notes="Title verified",
            evidence=opened[0],
        ),
        dict(
            finding_id="geometry",
            result="PASS",
            notes="Same geometry",
            evidence=opened[0],
        ),
    ]
    with pytest.raises(ValueError, match="REVIEW_CANDIDATE_NOT_PENDING"):
        decide(candidate, base_manifest, opened, "ACCEPT", retests=retests)
    with pytest.raises(ValueError, match="RETEST_NEEDS_CHANGED_GEOMETRY"):
        decide(candidate, new_manifest, opened, "ACCEPT", retests=retests)
    with pytest.raises(ValueError, match="REVIEW_HAS_OPEN_FINDINGS"):
        decide(candidate, new_manifest, opened, "ACCEPT", retests=retests[:1])
    still_red = decide(candidate, new_manifest, opened, "RED", retests=retests[:1])
    assert list(still_red["open_findings"]) == ["geometry"]
    assert still_red["status"] == "REQUIRES_REVISION"


def test_bent_wire_is_one_unbranched_physical_conductor():
    page = Page(1, "f", "Fixture", 420, 297)
    page.strokes = [
        Stroke(a, b, "wire", "w", "x", "y")
        for a, b in [((0, 0), (10, 0)), ((10, 0), (10, 10))]
    ]
    conductor_paths(page)
    page.strokes.append(Stroke((10, 0), (15, 0), "wire", "w", "x", "y"))
    with pytest.raises(ValueError, match="CONDUCTOR_NOT_A_PATH"):
        conductor_paths(page)
