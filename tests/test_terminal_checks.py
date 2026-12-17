"""Model captions and hash-bound original terminal evidence have distinct lifetimes."""

import pytest
from test_behavior import machine
from test_distribution import panel
from test_migration import preview, row

from panodraw_mcp.cli import invoke
from panodraw_mcp.store import json_bytes
from panodraw_mcp.terminal_checks import role_conflict, terminal_checks


@pytest.mark.parametrize(
    ("caption", "role"),
    [
        ("+ 48 V", "line"),
        ("-12.5 VDC", "line"),
        ("−5,5V", "neutral"),
        ("24vDC", "neutral"),
        ("Ｌ２", "return"),
        ("L1", "positive"),
        ("230 VAC", "return"),
        ("PE", "positive"),
        ("PE", "line"),
        ("L3", "pe"),
        ("N", "pe"),
        ("L1", "neutral"),
        ("N", "line"),
        ("N", "positive"),
        ("DC 24 V", "line"),
        ("AC 230 V", "positive"),
        ("24V⎓", "line"),
        ("230V~", "positive"),
    ],
)
def test_complete_power_legends_only(caption, role):
    assert role_conflict(caption, role)


@pytest.mark.parametrize(
    ("caption", "role"),
    [
        ("L1", "line"),
        ("T1", "line"),
        ("N", "neutral"),
        ("-48 VDC", "return"),
        ("+24V", "positive"),
        ("230 VAC", "line"),
        ("PE", "pe"),
        ("PE", "signal"),
        ("24V", "line"),
        ("13", "positive"),
        ("IN-L2", "positive"),
        ("OUT 24 VDC", "line"),
    ],
)
def test_unrelated_caption_does_not_invent_a_role(caption, role):
    assert role_conflict(caption, role) is None


def test_model_conflict_is_located_paged_and_cannot_pass_review(tmp_path):
    config = panel(1, False)
    for cmd in config["commands"]:
        if cmd.get("table") == "ports" and cmd["record"]["device"] == "pin1":
            cmd["record"]["label"] = "230 VAC"
    _, svc = machine(tmp_path, config)
    project, sha = svc.workspace.read("taps")
    data = dict(
        operation="evidence",
        project_id="taps",
        expected_sha256=sha,
        section="terminal_conflicts",
        limit=1,
    )
    first, second = [
        invoke(svc, "project", json_bytes(dict(data, offset=n))) for n in (0, 1)
    ]
    assert first["total"] == 2
    assert first["rows"][0]["side"] == "inner" and first["rows"][0]["wires"] == ["w1"]
    assert second["rows"][0]["position"] == "XT1:3"
    assert second["rows"][0]["wires"] == ["w20", "w21", "w22"]
    assert {first["rows"][0]["port"], second["rows"][0]["port"]} == {
        "pin1in",
        "pin1out",
    }
    assert first["terminal_checks"][1]["status"] == "NOT_APPLICABLE"
    assert first["qualification"] == "NOT_ASSESSED"
    code = "TERMINAL_LABEL_CONSISTENCY"
    for scope in ("all", "electrical", "drawing", "release"):
        report = svc.validate("taps", scope)
        assert report["status"] == "FAIL"
        assert (
            next(rule for rule in report["rules"] if rule["code"] == code)
            == first["terminal_checks"][0]
        )
    assert svc.workspace.read("taps")[1] == sha
    # A failed label audit must not erase an archived draft or prevent redlining it.
    svc.drawing("taps", "build", "candidate", sha)
    result = svc.verify("taps", "candidate")
    assert result["status"] == "PASS"

    def review(**kwargs):
        return invoke(svc, "review", json_bytes(dict(project_id="taps", **kwargs)))

    state = review(
        operation="start", goal={"id": "proof", "objective": "Inspect all pages"}
    )
    pending = review(
        operation="submit",
        expected_state_sha256=state["state_sha256"],
        candidate=dict(
            build_id="candidate",
            manifest_sha256=result["manifest_sha256"],
            designer="Draft Team",
        ),
    )
    assert code in pending["validate_all"]["mandatory_blockers"]
    assert pending["validate_all"]["failed"][code] == 2


def test_archive_uses_typed_mappings_and_original_positions_after_rename(active):
    svc, call, _ = active
    source = {
        "ports": {"a/b~x": {"project_terminal_label": "X1:7 / outer"}},
        "connector": [{"project_terminal_label": "X1:1 / outer"}],
        "unused": {"project_terminal_label": "X2:8 / inner"},
    }
    rows = [
        row("/ports/a~1b~0x", target="/ports/t-in"),
        row("/connector/0", target="/ports/t-out"),
        row("/unused", "archived", None),
    ]
    args, plan = preview(active, source, rows)
    svc.project("migrate", plan_sha256=plan["plan_sha256"], **args)
    pid = args["target_project_id"]
    p, sha = svc.workspace.read(pid)
    result = svc.project("evidence", pid, section="terminal_conflicts")
    assert [r["status"] for r in result["terminal_checks"]] == ["PASS", "FAIL"]
    assert result["terminal_checks"][1]["checked"] == 4
    assert result["total"] == 2
    assert {r["pointer"] for r in result["rows"]} == {"/ports/a~1b~0x"}
    assert {r["code"] for r in result["rows"]} == {
        "ARCHIVED_TERMINAL_POSITION",
        "ARCHIVED_TERMINAL_SIDE",
    }
    assert all(
        r["scope"] == "archive" and r["position"] == "X1:1" for r in result["rows"]
    )
    updated = dict(p.strips[0].model_dump(), tag="X9")
    call(
        "design",
        project_id=pid,
        expected_sha256=sha,
        commands=[dict(op="upsert", table="strips", record=updated)],
    )
    assert (
        svc.project("evidence", pid, section="terminal_conflicts")["rows"]
        == result["rows"]
    )
    with pytest.raises(ValueError, match="STALE_MODEL"):
        svc.project("evidence", pid, section="terminal_conflicts", expected_sha256=sha)
    path = svc.workspace.inside("projects", pid, "migration", "source.json")
    path.write_bytes(b"{}")
    with pytest.raises(ValueError, match="MIGRATION_AUDIT_MISMATCH"):
        terminal_checks(svc.workspace, p)
    with pytest.raises(ValueError, match="MAPPING_SOURCE_MISMATCH"):
        svc.validate(pid, "electrical")


def test_archive_alias_and_separate_side_are_audited(active):
    svc, _, _ = active
    source = {
        "ports": [
            {"project_terminal_label": "X1:1/in", "terminal_side": "INNER"},
            {
                "project_terminal_label": "X1:1 / out",
                "terminal_side": "OUTER",
                "connection_label": "X1:2",
            },
            {"project_terminal_label": "X1:1/innner"},
            {"project_terminal_label": "X1:1 / OUT", "connection_label": "aux.path"},
        ]
    }
    rows = [
        row("/ports/0", target="/ports/t-in"),
        row("/ports/1", "alias", "/ports/t-in"),
        row("/ports/2", "alias", "/ports/t-in"),
        row("/ports/3", target="/ports/t-out"),
    ]
    args, plan = preview(active, source, rows)
    svc.project("migrate", plan_sha256=plan["plan_sha256"], **args)
    rep = svc.project(
        "evidence", args["target_project_id"], section="terminal_conflicts"
    )
    assert all(r["disposition"] == "alias" for r in rep["rows"])
    assert sorted((r["field"], r["code"]) for r in rep["rows"]) == [
        ("connection_label", "ARCHIVED_TERMINAL_POSITION"),
        ("project_terminal_label", "ARCHIVED_SIDE_UNRECOGNIZED"),
        ("project_terminal_label", "ARCHIVED_TERMINAL_SIDE"),
        ("terminal_side", "ARCHIVED_TERMINAL_SIDE"),
    ]


def test_legend_check_separates_proposals_from_wires(tmp_path):
    cfg = panel(1, False)
    for cmd in cfg["commands"]:
        if cmd.get("table") == "ports" and cmd["record"]["id"] == "pin1out":
            cmd["record"]["label"] = "L3"
    _, svc = machine(tmp_path, cfg)
    model, _ = svc.workspace.read("taps")
    model._proposed_wires = frozenset({"w20", "w21"})
    _, (issue,) = terminal_checks(svc.workspace, model)
    assert issue["wires"] == ["w22"]
    assert issue["proposed_wires"] == ["w20", "w21"]
