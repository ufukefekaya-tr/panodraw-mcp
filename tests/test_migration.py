import json

import pytest

from panodraw_mcp.migration import _plan
from panodraw_mcp.project_codec import parse_record
from panodraw_mcp.store import digest, json_bytes


def bundle(service, data, rows):
    root = service.workspace.root / "imports" / "test"
    root.mkdir(parents=True, exist_ok=True)
    raw = json_bytes(data)
    (root / "source.json").write_bytes(raw)
    (root / "mapping.json").write_bytes(
        json_bytes(
            dict(
                schema_version="panodraw.mapping/v1",
                source_sha256=digest(raw),
                rows=rows,
            )
        )
    )
    return root


def row(pointer, kind="mapped", target="/devices/plc"):
    return dict(pointer=pointer, disposition=kind, target=target, reason="Fixture")


def preview(active, source, rows, **extra):
    service, _, state = active
    base = bundle(service, source, rows)
    if extra:
        path = base / "mapping.json"
        path.write_bytes(json_bytes({**json.loads(path.read_bytes()), **extra}))
    args = dict(
        project_id=state["id"],
        target_project_id="validated",
        expected_sha256=service.workspace.read(state["id"])[1],
        bundle_id="test",
    )
    return args, service.project("migration_preview", **args)


def test_unbound_swap_changes_crosswalk_and_cannot_pass_review(active):
    source = {"devices": [dict(id="a"), dict(id="b")]}
    rows = [row("/devices/0"), row("/devices/1", target="/devices/button")]
    args, first = preview(active, source, rows)
    rows[0]["target"], rows[1]["target"] = rows[1]["target"], rows[0]["target"]
    _, second = preview(active, source, rows)
    assert first["crosswalk_sha256"] != second["crosswalk_sha256"]
    assert first["declared_only"] == second["declared_only"] == 2
    assert second["qualification"] == "NOT_ASSESSED"
    with pytest.raises(ValueError, match="STALE_MIGRATION_PLAN"):
        active[0].project("migrate", plan_sha256=first["plan_sha256"], **args)
    with pytest.raises(ValueError, match="MAPPING_REQUIRES_INDIVIDUAL_RECORD"):
        preview(active, source, [row("/devices")])
    with pytest.raises(ValueError, match="SOURCE_DOCUMENT_DIGEST_MISMATCH"):
        preview(active, source, rows, document_source="demo")


def split_wire():
    source = dict(
        ports={"left": {}, "right": {}, "third": {}},
        nets={"signal": {}},
        segments=[
            {
                "from": "left",
                "to": "joint",
                "net_id": "signal",
                "number": "202",
                "id": "a",
            },
            {
                "from": "joint",
                "to": "right",
                "net_id": "signal",
                "number": "202B",
                "id": "b",
            },
        ],
    )
    rows = [
        row("/ports/left", target="/ports/t-in"),
        row("/ports/right", target="/ports/di"),
        row("/ports/third", target="/ports/s-out"),
        row("/nets/signal", target="/nets/signal"),
        row("/segments/0", target="/wires/s-panel")
        | dict(expect=dict(kind="wire", a="/segments/0/from", b="/segments/1/to")),
        row("/segments/1", "alias", "/wires/s-panel"),
    ]
    return source, rows


@pytest.mark.parametrize(
    "change,code",
    [
        ({"from": "detached"}, "INVALID_FRAGMENT_CHAIN"),
        ({"to": "third"}, "WIRE_ENDPOINT_MISMATCH"),
        (
            {"physical_to": "third", "physical_from": "left", "physical_wire_id": "a"},
            "PHYSICAL_SEGMENT_MISMATCH",
        ),
    ],
)
def test_split_wire_requires_correct_connected_ends(active, change, code):
    source, rows = split_wire()
    assert preview(active, source, rows)[1]["typed_comparisons"] == 2
    source["segments"][1].update(change)
    with pytest.raises(ValueError, match=code):
        preview(active, source, rows)


@pytest.mark.parametrize(
    "change",
    [
        {"target_port_id": "different"},
        {"target_device_id": "other"},
        {"status": "REVOKED"},
        {"supported_value": "P2"},
        {"device_model": "OTHER"},
        {"locator": ""},
    ],
)
def test_typed_pin_matches_owner_value_document_and_status(active, change):
    service, call, state = active
    p, sha = service.workspace.read(state["id"])
    part = next(d for d in p.devices if d.id == "plc")
    doc = digest(b"fixture")
    record = dict(
        id="manual",
        kind="manufacturer",
        reference="Page",
        title="Fixture",
        document_sha256=doc,
    )
    call(
        "design",
        project_id=p.id,
        expected_sha256=sha,
        commands=[
            dict(op="upsert", table="sources", record=record),
            dict(
                op="upsert",
                table="devices",
                record=part.model_dump()
                | dict(manufacturer="A", model="M", part_source="manual"),
            ),
        ],
    )
    proof = dict(
        status="VERIFIED",
        authority="MANUFACTURER_DOCUMENT",
        sha256=doc,
        locator="p.1",
        target_port_id="spare",
        target_device_id="controller",
        supported_value="P1",
        device_model="A M",
    )
    source = dict(
        devices=[dict(id="controller", manufacturer_model="A M")],
        ports=dict(
            spare=dict(device_id="controller", physical_pin="P1", binding=proof)
        ),
    )
    rows = [
        row("/devices/0"),
        row("/ports/spare", "unresolved", None)
        | dict(
            expect=dict(
                kind="pin", binding="/ports/spare/binding", source="manual", open=True
            )
        ),
    ]
    assert preview(active, source, rows)[1]["typed_comparisons"] == 1
    proof.update(change)
    with pytest.raises(ValueError, match="PIN_"):
        preview(active, source, rows)


def test_typed_proposal_cannot_become_installed(active):
    service, _, _ = active
    source = dict(
        ports={"a": {}, "b": {}},
        nets={
            "n": dict(ports=["a", "b"]),
            "spare": dict(ports=["c"], potential="pending"),
        },
        links=[{"id": "link", "from": "a", "to": "b", "net_id": "n"}],
    )
    rows = [
        row("/ports", "archived", None),
        row("/nets/n", "archived", None),
        row("/nets/spare", "archived", None) | dict(expect=dict(kind="net_intent")),
        row("/links/0", "proposed", None)
        | dict(expect=dict(kind="link", protocol="ethernet")),
    ]
    args, plan = preview(active, source, rows)
    service.project("migrate", plan_sha256=plan["plan_sha256"], **args)
    graph = service.connectivity("validated")
    assert (
        not graph["network_segments"]
        and not service.reports("validated", "network")["rows"]
    )
    assert graph["proposed_interfaces"][0]["status"] == "PROPOSED"
    assert graph["source_net_intents"][0]["ports"] == ["c"]
    rules = {r["code"]: r for r in service.validate("validated")["rules"]}
    assert rules["SOURCE_RECONCILIATION"]["status"] == "FAIL"
    assert rules["PORT_CAPACITY"]["status"] == "NOT_RUN"
    del source["ports"]["a"]
    with pytest.raises(ValueError, match="PROPOSED_ENDPOINT_MISSING"):
        _plan(
            {
                "source.json": json_bytes(source),
                "mapping.json": json_bytes(
                    dict(
                        schema_version="panodraw.mapping/v1",
                        rows=rows,
                        source_sha256=digest(json_bytes(source)),
                    )
                ),
                "v1.json": (
                    service.workspace.root
                    / "projects"
                    / args["project_id"]
                    / "project.json"
                ).read_bytes(),
            },
            "new",
        )


def test_native_v2_preserves_declarations_across_restore(active):
    service, call, _ = active
    created = call(
        "project",
        operation="create",
        project_id="new",
        title="New",
        document="A",
        project_version="v2",
    )
    assert created["schema_version"] == "panodraw.project/v2"
    changed = call(
        "design",
        project_id="new",
        expected_sha256=created["model_sha256"],
        commands=[
            dict(
                op="upsert",
                table="sources",
                record=dict(
                    id="s",
                    kind="user_decision",
                    title="Decision",
                    reference="Local fixture",
                ),
            ),
            dict(
                op="declarations",
                value=dict(
                    requirements=[
                        dict(
                            id="open",
                            source="s",
                            subject="Connector",
                            reason="Missing data",
                        )
                    ]
                ),
            ),
        ],
    )
    assert changed["reconciliation"]["open_questions"]
    assert service.revision("new", "diff", created["model_sha256"])[
        "declarations_changed"
    ]
    restored = service.revision(
        "new", "restore", created["model_sha256"], changed["model_sha256"]
    )
    assert (
        restored["revision"] == 3 and not restored["reconciliation"]["open_questions"]
    )


@pytest.mark.parametrize("value", [b'{"x":NaN}', b'{"x":1e309}', b'{"x":0,"x":1}'])
def test_noncanonical_snapshot_rejected(value):
    with pytest.raises(ValueError):
        parse_record(value)


def test_migrate_roundtrip(active):
    service, call, state = active
    old = service.workspace.root / "projects" / state["id"]
    initial = (old / "project.json").read_bytes()
    bundle(
        service,
        {"devices": ["one", "two"], "open": {}},
        [row("/devices/0"), row("/devices/1", "alias"), row("/open", "archived", None)],
    )
    args = dict(
        project_id=state["id"],
        target_project_id="copy",
        expected_sha256=digest(initial),
        bundle_id="test",
    )
    preview = call("project", operation="migration_preview", **args)
    assert not (old.parent / "copy").exists()
    assert preview["source_roots"] == 2
    assert preview["dispositions"] == dict(mapped=1, alias=1, archived=1)
    with pytest.raises(ValueError, match="STALE_MIGRATION_PLAN"):
        call("project", operation="migrate", plan_sha256="0" * 64, **args)
    result = call(
        "project", operation="migrate", plan_sha256=preview["plan_sha256"], **args
    )
    assert result == preview
    assert (old / "project.json").read_bytes() == initial
    assert service.project("migration_audit", "copy")["current"]
    service.drawing("copy", "build", "new", result["model_sha256"])
    assert service.verify("copy", "new")["current"]
    service.numbering("copy", result["model_sha256"])
    assert not service.project("migration_audit", "copy")["current"]
    with pytest.raises(FileExistsError, match="TARGET_EXISTS"):
        call("project", operation="migrate", plan_sha256=preview["plan_sha256"], **args)
    (old.parent / "copy" / "migration" / "source.json").write_bytes(b"{}")
    with pytest.raises(ValueError, match="MAPPING_SOURCE_MISMATCH"):
        service.project("migration_audit", "copy")


@pytest.mark.parametrize(
    ("rows", "code"),
    [
        ([row("/a")], "UNMAPPED_SOURCE"),
        ([row("/a"), row("/b")], "MAPPING_TARGET_COLLISION"),
        ([row("/a"), row("/b", "alias", "/devices/button")], "ORPHAN_ALIAS"),
        (
            [row("/a"), row("/b", "alias"), row("/b/0", "archived", None)],
            "OVERLAPPING_SOURCE_POINTER",
        ),
        ([row("/a"), row("/b", "alias", "/devices/missing")], "UNKNOWN_TARGET"),
    ],
)
def test_reject_bad_mapping(active, rows, code):
    service, _, state = active
    bundle(service, {"a": 1, "b": [2]}, rows)
    with pytest.raises(ValueError, match=code):
        service.project(
            "migration_preview",
            state["id"],
            target_project_id="other",
            expected_sha256=state["model_sha256"],
            bundle_id="test",
        )
