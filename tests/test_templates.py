from panodraw_mcp.cli import invoke
from panodraw_mcp.scene import make_scene, snapshot
from panodraw_mcp.service import Panodraw
from panodraw_mcp.store import Workspace, json_bytes


def test_two_enclosure_explicit_field_link(active):
    service, call, status = active
    commands = [
        {
            "op": "upsert",
            "table": "devices",
            "record": {
                "id": "sensor-2",
                "tag": "B2",
                "kind": "sensor",
                "enclosure": "remote",
                "source": "demo",
            },
        },
        {
            "op": "upsert",
            "table": "ports",
            "record": {
                "id": "remote-signal",
                "device": "sensor-2",
                "label": "OUT",
                "source": "demo",
            },
        },
        {
            "op": "upsert",
            "table": "ports",
            "record": {
                "id": "di-2",
                "device": "plc",
                "label": "DI 2",
                "source": "demo",
            },
        },
        {
            "op": "field_link",
            "request": {
                "id": "second-in",
                "title": "Remote guard indication",
                "source": "demo",
                "direction": "DI",
                "field_port": "remote-signal",
                "plc_port": "di-2",
                "strip": "strip",
                "terminal_position": "2",
                "potential": "signal",
            },
        },
    ]
    updated = call(
        "design",
        project_id="demo-panel",
        expected_sha256=status["model_sha256"],
        commands=commands,
    )
    p, _ = service.workspace.read("demo-panel")
    assert p.channels[1].terminal == "second-in-terminal"
    assert call(
        "connectivity", project_id="demo-panel", start="di-2", end="remote-signal"
    )["connected"]
    assert (
        call("validate", project_id="demo-panel", scope="connectivity")["status"]
        == "PASS"
    )
    call(
        "drawing",
        project_id="demo-panel",
        operation="build",
        build_id="remote",
        expected_sha256=updated["model_sha256"],
    )
    result = call("verify", project_id="demo-panel", build_id="remote")
    assert result["profiles"]["TECHNICAL"]["wires"] == 20


def test_split_contact_keeps_no_nc_visible(active):
    service, call, status = active
    carrier = call(
        "design",
        project_id="demo-panel",
        expected_sha256=status["model_sha256"],
        commands=[{"op": "profile", "profile": {"paper": "A4"}}],
    )
    project, _ = service.workspace.read("demo-panel")
    path = next(
        link for link in project.device_paths if link.id == "drive-1-controller-path-1"
    )
    before = snapshot(make_scene(project, "TECHNICAL"))
    assert any(
        label["text"].startswith("F-NO /")
        for page in before
        for label in page["labels"]
    )
    call(
        "design",
        project_id="demo-panel",
        expected_sha256=carrier["model_sha256"],
        commands=[
            {
                "op": "upsert",
                "table": "device_paths",
                "record": {**path.model_dump(), "kind": "normally_closed"},
            }
        ],
    )
    after = snapshot(make_scene(service.workspace.read("demo-panel")[0], "TECHNICAL"))
    assert any(
        label["text"].startswith("F-NC /") for page in after for label in page["labels"]
    )
    assert before != after


def test_new_unrelated_monitoring_panel(tmp_path):
    service = Panodraw(Workspace(tmp_path / "monitoring"))

    def call(name, **payload):
        return invoke(service, name, json_bytes(payload))

    created = call(
        "project",
        operation="create",
        project_id="water-monitor",
        title="Water monitoring",
        document="W-100",
        issue_date="2026-11-01",
    )
    ref = {"source": "sample"}
    records = [
        (
            "sources",
            dict(
                id="sample",
                kind="synthetic",
                reference="Water test",
                title="Synthetic project",
            ),
        ),
        (
            "devices",
            dict(id="panel-plc", kind="plc", tag="A10", enclosure="panel", **ref),
        ),
        (
            "devices",
            dict(id="level-probe", kind="sensor", tag="LT50", enclosure="tank", **ref),
        ),
        ("ports", dict(id="level", device="level-probe", label="LEVEL", **ref)),
        ("ports", dict(id="measurement", device="panel-plc", label="AI 4", **ref)),
        ("strips", dict(id="analog-strip", tag="X5", enclosure="panel", **ref)),
        ("potentials", dict(id="level-signal", role="signal", label="Level", **ref)),
    ]
    commands = [dict(op="upsert", table=name, record=data) for name, data in records]
    commands += [
        dict(
            op="field_link",
            request=dict(
                id="level-link",
                title="Level measurement",
                direction="AI",
                field_port="level",
                plc_port="measurement",
                strip="analog-strip",
                terminal_position="4",
                potential="level-signal",
                **ref,
            ),
        )
    ]
    state = call(
        "design",
        project_id="water-monitor",
        expected_sha256=created["model_sha256"],
        commands=commands,
    )
    call(
        "drawing",
        project_id="water-monitor",
        operation="build",
        build_id="level",
        expected_sha256=state["model_sha256"],
    )
    result = call("verify", project_id="water-monitor", build_id="level")
    assert result["profiles"]["TECHNICAL"]["wires"] == 2
    assert result["profiles"]["TECHNICAL"]["pages"] == 1
