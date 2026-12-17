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


def pin_data(active):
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
    return source, rows, proof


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
    source, rows, proof = pin_data(active)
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
    (gap,) = service.project("evidence", "validated", section="gaps")["rows"]
    assert gap["pointer"] == "/links/0" and gap["disposition"] == "proposed"
    assert gap["current"]["kind"] == "proposal"
    assert gap["current"]["origin"] == "imported"
    assert gap["current"]["status"] == "PROPOSED"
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


def test_archived_default_fields_reproduce_earlier_migration(active):
    service, _, state = active
    source = service.workspace.root / "projects" / state["id"] / "project.json"
    raw = json.loads(source.read_bytes())
    raw.update(revision=1, parent=None)
    for core in raw["cores"]:
        core.pop("spare", None)
    files = {"v1.json": json_bytes(raw)}
    model, crosswalk, _ = _plan(files, "archived", legacy_defaults=True)
    # Pinned by running the pre-spare, pre-module-bus wheel on this v1 input.
    assert (
        digest(model)
        == "adb39db792ac28ea2fc8d487368f229d0bb9ba870a9c579ed81e7d6d2d4c07de"
    )
    assert (
        digest(crosswalk)
        == "f07529f8102ce629c8b669e42049d5b217b0f8250ec437fda3515bd40268d38e"
    )
    target = service.workspace.root / "projects" / "archived"
    archive = target / "migration"
    archive.mkdir(parents=True)
    (target / "project.json").write_bytes(model)
    (archive / "v1.json").write_bytes(files["v1.json"])
    (archive / "crosswalk.json").write_bytes(crosswalk)
    assert service.project("migration_audit", "archived")["current"]
    assert (target / "project.json").read_bytes() == model
    (archive / "crosswalk.json").write_bytes(crosswalk + b" ")
    with pytest.raises(ValueError, match="MIGRATION_AUDIT_MISMATCH"):
        service.workspace.read("archived")
    (archive / "crosswalk.json").write_bytes(crosswalk)
    raw["cores"][0]["spare"] = False
    (archive / "v1.json").write_bytes(json_bytes(raw))
    with pytest.raises(ValueError, match="MIGRATION_AUDIT_MISMATCH"):
        service.workspace.read("archived")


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


@pytest.mark.parametrize("is_open", [True, False])
def test_evidence_only_hashes_local_objects_and_preserves_model_identity(
    active, is_open
):
    service, call, _ = active
    source, rows, proof = pin_data(active)
    if not is_open:
        rows[1]["expect"].update(open=False, port="di")
    args, plan = preview(active, source, rows)
    service.project("migrate", plan_sha256=plan["plan_sha256"], **args)
    pid = args["target_project_id"]
    project, sha = service.workspace.read(pid)
    request = dict(operation="evidence", project_id=pid, expected_sha256=sha)

    def evidence(section="pins", **options):
        return call("project", **request, section=section, **options)

    before = evidence()
    assert before["rows"][0]["binding"] == (
        "OPEN_DECLARATION" if is_open else "UNBOUND"
    )
    assert before["rows"][0]["document_check"] == "NOT_RUN"
    (original,) = evidence("gaps")["rows"]
    assert original["pointer"] == "/ports/spare"
    assert original["current"] == {"kind": "pin", **before["rows"][0]}
    assert original["disposition"] == "unresolved"
    assert len(evidence("documents", limit=1)["rows"]) == 1
    assert not evidence("documents", offset=99)["rows"]
    with pytest.raises(ValueError, match="INVALID_REPORT_WINDOW"):
        evidence(limit=0)
    with pytest.raises(ValueError, match="STALE_MODEL"):
        service.project("evidence", pid, expected_sha256="0" * 64)
    path = service.workspace.root / "evidence" / proof["sha256"]
    assert not path.parent.exists()
    path.parent.mkdir()
    path.write_bytes(b"Fixture")
    wrong = evidence()
    assert wrong["rows"][0]["document_check"] == "FAIL"
    path.write_bytes(b"fixture")
    good = evidence()
    assert len({r["evidence_sha256"] for r in (before, wrong, good)}) == 3
    assert good["rows"][0]["document_check"] == "PASS"
    assert good["rows"][0]["status"] == "DECLARED_UNVERIFIED"
    (checked,) = evidence("gaps")["rows"]
    assert checked == {**original, "current": {"kind": "pin", **good["rows"][0]}}
    assert good["qualification"] == "NOT_ASSESSED" and not good["construction_release"]
    assert service.workspace.read(pid)[1] == sha
    device = next(x for x in project.devices if x.id == "plc").model_dump()

    def edit(table, record):
        return call(
            "design",
            project_id=pid,
            expected_sha256=sha,
            commands=[dict(op="upsert", table=table, record=record)],
        )

    with pytest.raises(ValueError, match="PIN_DEVICE_MODEL_MISMATCH"):
        edit("devices", dict(device, model="OTHER"))
    assert service.workspace.read(pid)[1] == sha
    port = next(x for x in project.ports if x.id == "di").model_dump()
    if is_open:
        with pytest.raises(ValueError, match="PIN_TARGET_CONFLICT"):
            edit("ports", dict(port, physical_pin="p1", pin_source="manual"))
        assert service.workspace.read(pid)[1] == sha
    else:
        updated = dict(port, physical_pin="P1", pin_source="manual")
        other = next(x for x in project.sources if x.id == "manual").model_dump()
        with pytest.raises(ValueError, match="PIN_TARGET_MISMATCH"):
            call(
                "design",
                project_id=pid,
                expected_sha256=sha,
                commands=[
                    dict(op="upsert", table="sources", record=dict(other, id="second")),
                    dict(
                        op="upsert",
                        table="ports",
                        record=dict(updated, pin_source="second"),
                    ),
                ],
            )
        edit("ports", updated)
        now = service.project("evidence", pid, section="pins")
        assert now["pin_bindings"] == {"BOUND": 1}
        assert now["rows"][0]["wires"] == ["s-panel"]
        (revised,) = service.project("evidence", pid, section="gaps")["rows"]
        assert revised == {**original, "current": {"kind": "pin", **now["rows"][0]}}
        path.write_bytes(b"replaced")
        (changed,) = service.project("evidence", pid, section="gaps")["rows"]
        assert changed["current"]["binding"] == "BOUND"
        assert changed["current"]["document_check"] == "FAIL"
        assert changed["current"]["status"] == "DECLARED_UNVERIFIED"
        # A changed part in a manually edited revision must fail at readback too.
        file = service.workspace.inside("projects", pid, "project.json")
        data = json.loads(file.read_bytes())
        next(x for x in data["devices"] if x["id"] == "plc")["model"] = "OTHER"
        file.write_bytes(json_bytes(data))
        with pytest.raises(ValueError, match="PIN_DEVICE_MODEL_MISMATCH"):
            service.project("evidence", pid)


def test_proposed_fragment_is_visible_but_cannot_complete_a_trace(active):
    from pypdf import PdfReader

    service, _, _ = active
    source, rows = split_wire()
    source["segments"][1]["connection_class"] = "PROPOSED_INTERFACE"
    args, plan = preview(active, source, rows)
    assert plan["proposed_wires"] == ["s-panel"]
    service.project("migrate", plan_sha256=plan["plan_sha256"], **args)
    pid = args["target_project_id"]
    overview = service.connectivity(pid)
    wire = overview["proposed_wires"][0]
    replacement = dict(
        op="upsert",
        table="wires",
        record=dict(wire, id="changed", a=wire["b"], b=wire["a"]),
    )
    with pytest.raises(ValueError, match="PROPOSED_WIRE_MISMATCH"):
        active[1](
            "design",
            project_id=pid,
            expected_sha256=plan["model_sha256"],
            commands=[dict(op="remove", table="wires", id=wire["id"]), replacement],
        )
    replacement["record"]["number"] = "1289"
    with pytest.raises(ValueError, match="PROPOSED_WIRE_CONFLICT"):
        active[1](
            "design",
            project_id=pid,
            expected_sha256=plan["model_sha256"],
            commands=[replacement],
        )
    assert [w["id"] for w in overview["proposed_wires"]] == ["s-panel"]
    assert "s-panel" not in {w["id"] for w in overview["wires"]}
    for mode in ("physical", "functional"):
        result = service.connectivity(pid, "s-out", "di", mode)
        assert not result["connected"]
    rules = {r["code"]: r["status"] for r in service.validate(pid)["rules"]}
    assert rules["PROPOSED_INTERFACE_WIRES"] == "FAIL"
    assert rules["NET_CONTINUITY"] == rules["ACTIVE_IO_WIRED"] == "NOT_RUN"
    built = service.drawing(pid, "build", "draft", plan["model_sha256"])
    assert built["terminal_plan"]["proposed_inner"] == 1
    folder = service.workspace.build_path(pid, "draft")
    terminals = json.loads((folder / "lists/terminals.json").read_bytes())
    assert terminals[0]["inner_proposed_ids"] == "s-panel"
    assert terminals[0]["outer_proposed_ids"] == ""
    for file in (
        "TECHNICAL/drawing.pdf",
        "lists/terminal-plan.pdf",
        "lists/schedules.pdf",
    ):
        assert any(
            "ÖNERİ" in page.extract_text() for page in PdfReader(folder / file).pages
        )
    assert service.verify(pid, "draft")["current"]
    service.numbering(pid, plan["model_sha256"])
    assert not service.verify(pid, "draft")["current"]
    assert not service.connectivity(pid, "t-in", "di")["connected"]


def test_terminal_side_open_is_distinct_from_continuation_padding(active):
    from panodraw_mcp.output import list_rows
    from panodraw_mcp.scene import make_scene
    from panodraw_mcp.schedules import schedules

    svc, _, state = active
    model, _ = svc.workspace.read(state["id"])
    first = next(w for w in model.wires if w.id == "s-panel")
    second = first.model_copy(update={"id": "another-lead", "number": "887"})
    for outer, expected in [(True, 0), (False, 2)]:
        wires = [w for w in model.wires if outer or w.id != "s-field"] + [second]
        panel = model.model_copy(update={"wires": wires})
        report = schedules(panel, make_scene(panel), list_rows(panel))
        labels = [
            label.text for page in report["terminal-plan"] for label in page.labels
        ]
        assert labels.count("AÇIK") == expected
        assert labels.count("887") == 1
