"""New revision checks must not prevent reading archived v1 snapshots."""

from pathlib import Path

import pytest

from panodraw_mcp.iec import assess
from panodraw_mcp.model import Project
from panodraw_mcp.store import digest, json_bytes


def upsert(table, **record):
    return {"op": "upsert", "table": table, "record": record}


def replace(p, table, key, **changes):
    obj = next(x for x in getattr(p, table) if x.id == key)
    return upsert(table, **(obj.model_dump() | changes))


def edit(active, *commands):
    service, call, state = active
    p, sha = service.workspace.read(state["id"])
    return call("design", project_id=p.id, expected_sha256=sha, commands=list(commands))


def rules(report):
    return {r["code"]: r for r in report["rules"]}


decision = upsert(
    "sources",
    id="choice",
    kind="user_decision",
    title="Fixture decision",
    reference="Local fixture",
)

document = upsert(
    "sources",
    id="doc",
    kind="manufacturer",
    title="Fixture",
    reference="Fixture p.2",
    document_sha256=digest(b"test fixture only"),
)


@pytest.mark.parametrize(
    "placeholder",
    [
        "TBD",
        "PIN?",
        "CN?",
        "UNKNOWN",
        "UNVERIFIED",
        "unverified",
        "PIN ?",
        "CN?/PIN?",
        "CN2/TBD",
        "CN1:UNKNOWN",
    ],
)
@pytest.mark.parametrize(
    ("table", "key", "field", "reference"),
    [
        ("ports", "di", "physical_pin", "pin_source"),
        ("devices", "plc", "model", "part_source"),
        ("channels", "di-0", "address", "address_source"),
    ],
)
def test_placeholder_is_not_a_physical_claim(
    active, placeholder, table, key, field, reference
):
    p, _ = active[0].workspace.read(active[2]["id"])
    patch = {field: placeholder, reference: "doc"}
    with pytest.raises(ValueError, match=f"PLACEHOLDER_CLAIM {table}/{key}"):
        edit(active, document, replace(p, table, key, **patch))


@pytest.mark.parametrize("address", ["%IX0.0", "I:0/0", "Local:1:I.Data.0", "%I0.0"])
def test_manufacturer_io_address_is_still_a_declaration(active, address):
    service, _, state = active
    p, _ = service.workspace.read(state["id"])
    edit(
        active,
        document,
        replace(p, "channels", "di-0", address=address, address_source="doc"),
    )
    result = rules(service.validate(p.id, "all"))["MANUFACTURER_CLAIMS"]
    assert result["status"] == "NOT_RUN"
    assert result["claims"] == [
        dict(
            subject="channels/di-0",
            source="doc",
            document_sha256=document["record"]["document_sha256"],
            claim_status="DECLARED_UNVERIFIED",
        )
    ]


@pytest.mark.parametrize(
    "table,key,patch,code,subject",
    [
        (
            "ports",
            "di",
            {"physical_pin": "P1", "pin_source": "demo"},
            "MANUFACTURER_EVIDENCE_REQUIRED",
            "ports/di",
        ),
        (
            "devices",
            "plc",
            {"model": "Model1", "part_source": "demo"},
            "MANUFACTURER_EVIDENCE_REQUIRED",
            "devices/plc",
        ),
        (
            "wires",
            "s-panel",
            {"id": "reverse", "a": "di", "b": "t-in", "number": "203"},
            "DUPLICATE_CONDUCTOR",
            "s-panel",
        ),
        ("wires", "in-l1", {"number": "0202"}, "DUPLICATE_WIRE_NUMBER", "s-panel"),
        ("ports", "dist-l1", {"role": "signal"}, "POTENTIAL_ROLE_MISMATCH", "dist-l1"),
        ("ports", "aux", {"role": "signal"}, "POTENTIAL_ROLE_MISMATCH", "aux"),
        ("ports", "di", {"pe_origin": True}, "INVALID_PE_ORIGIN", "di"),
        (
            "ports",
            "drive-1-motor-PE",
            {"pe_origin": True},
            "INVALID_PE_ORIGIN",
            "drive-1-motor-PE",
        ),
        (
            "channels",
            "di-0",
            {"address": "Х0.0", "address_source": "choice"},
            "INVALID_CHANNEL_ADDRESS",
            "di-0",
        ),
        (
            "channels",
            "di-0",
            {"address": "Ｘ０．０", "address_source": "choice"},
            "INVALID_CHANNEL_ADDRESS",
            "di-0",
        ),
        (
            "channels",
            "di-0",
            {"address": "X0.0", "address_source": "demo"},
            "ADDRESS_EVIDENCE_REQUIRED",
            "di-0",
        ),
    ],
)
def test_physical_conflict_is_atomic(active, table, key, patch, code, subject):
    service, _, state = active
    p, sha = service.workspace.read(state["id"])
    with pytest.raises(ValueError, match=code) as exc:
        edit(active, decision, replace(p, table, key, **patch))
    assert subject in str(exc.value)
    assert service.workspace.read(p.id)[1] == sha


@pytest.mark.parametrize("sha", [None, "0" * 64])
def test_manufacturer_document_required(active, sha):
    p, _ = active[0].workspace.read(active[2]["id"])
    with pytest.raises(ValueError, match="MANUFACTURER_DOCUMENT_SHA256_REQUIRED doc"):
        edit(
            active,
            upsert(
                "sources",
                id="doc",
                kind="manufacturer",
                title="Fixture",
                reference="Fixture page 2",
                document_sha256=sha,
            ),
            replace(p, "ports", "di", physical_pin="P1", pin_source="doc"),
        )


def test_declared_brand_and_document_hash_do_not_verify_claims(active):
    service, _, state = active
    p, _ = service.workspace.read(state["id"])
    edit(
        active,
        decision,
        document,
        replace(p, "devices", "plc", manufacturer="Fixture brand", source="choice"),
        replace(p, "ports", "di", physical_pin="CN1/PIN7", pin_source="doc"),
        replace(p, "devices", "button", model="Fixture part", part_source="doc"),
    )
    result = rules(service.validate(p.id, "electrical"))["MANUFACTURER_CLAIMS"]
    assert result["status"] == "NOT_RUN"
    claims = {i["subject"]: i for i in result["claims"]}
    assert all(i["claim_status"] == "DECLARED_UNVERIFIED" for i in claims.values())
    assert claims["devices/plc"]["document_sha256"] is None
    assert (
        claims["ports/di"]["document_sha256"] == document["record"]["document_sha256"]
    )
    assert claims["devices/button"]["source"] == "doc"


def test_numbering_reserves_numeric_alias_without_reprinting(active):
    service, _, state = active
    p, _ = service.workspace.read(state["id"])
    new = edit(active, replace(p, "wires", "in-l1", number="01"))
    result = service.numbering(p.id, new["model_sha256"])
    assert "1" not in result["assigned"].values()
    assert "2" in result["assigned"].values()
    assert (
        next(w.number for w in service.workspace.read(p.id)[0].wires if w.id == "in-l1")
        == "01"
    )


def test_casefold_address_per_controller(active):
    service, _, state = active
    p, _ = service.workspace.read(state["id"])
    edit(
        active,
        decision,
        replace(p, "channels", "di-0", address="%IX0.0", address_source="choice"),
        replace(p, "devices", "plc", id="other", tag="PLC2"),
        replace(p, "ports", "di", id="second", device="other"),
        replace(
            p,
            "channels",
            "di-0",
            id="new",
            port="second",
            address="%ix0.0",
            address_source="choice",
        ),
    )
    p, _ = service.workspace.read(p.id)
    with pytest.raises(ValueError, match="DUPLICATE channel address"):
        edit(active, replace(p, "ports", "second", device="plc"))


def test_equal_voltage_still_requires_matching_current_type(active):
    service, _, state = active
    p, _ = service.workspace.read(state["id"])
    edit(
        active,
        replace(p, "potentials", "signal", voltage_v=24, current_type="dc"),
        replace(p, "ports", "di", voltage_v=24, current_type="dc"),
    )
    p, _ = service.workspace.read(p.id)
    with pytest.raises(ValueError, match="CURRENT_TYPE_MISMATCH signal"):
        edit(active, replace(p, "ports", "di", current_type="ac"))
    with pytest.raises(ValueError, match="VOLTAGE_MISMATCH signal"):
        edit(active, replace(p, "ports", "di", voltage_v=12))


def test_nc_unknown_phase_is_unassessed_distinct_phases_fail(active):
    service, _, state = active
    p, _ = service.workspace.read(state["id"])
    path = "drive-1-controller-path-1"
    edit(
        active,
        replace(p, "device_paths", path, kind="normally_closed"),
        replace(p, "potentials", "l2", id="alternative"),
        replace(p, "nets", "drive-1-load-1", potential="alternative"),
    )
    report = rules(service.validate(p.id, "all"))
    assert report["CONTACT_PHASE_UNRESOLVED"]["status"] == "NOT_RUN"
    assert report["CONTACT_PHASE_UNRESOLVED"]["objects"] == [path]
    p, _ = service.workspace.read(p.id)
    with pytest.raises(ValueError, match=f"CONTACT_PHASE_MISMATCH {path}"):
        edit(
            active,
            replace(p, "potentials", "l1", phase="L1"),
            replace(p, "potentials", "alternative", phase="L2"),
        )


def test_pe_requires_explicit_origin_and_cannot_end_at_an_isolated_psu(active):
    service, _, state = active
    p, _ = service.workspace.read(state["id"])
    edit(active, replace(p, "ports", "src-pe", pe_origin=False))
    before = rules(service.validate(p.id, "iec"))
    assert before["PROTECTIVE_BONDING_MODEL_PATH"]["status"] == "NOT_RUN"
    edit(
        active,
        replace(p, "ports", "src-pe", pe_origin=True),
        replace(p, "ports", "dist-pe", id="psu-pe", device="ps"),
        replace(p, "nets", "pe", id="isolated"),
        replace(p, "wires", "drive-1-protective-earth", a="psu-pe", net="isolated"),
    )
    result = rules(service.validate(p.id, "iec"))
    assert result["PROTECTIVE_BONDING_MODEL_PATH"]["status"] == "FAIL"
    assert result["PROTECTIVE_BONDING_MODEL_PATH"]["objects"] == [
        "drive-1-motor-PE",
        "psu-pe",
    ]
    assert result["PROTECTIVE_BONDING_DRAWN_PATH"]["status"] == "NOT_RUN"


def test_read_legacy_conflict_but_block_writes_plan_build_and_restore(active):
    service, _, state = active
    p, _ = service.workspace.read(state["id"])
    old = p.model_dump(mode="json", exclude_defaults=True)
    old["schema_version"] = "panodraw.project/v1"
    next(x for x in old["ports"] if x["id"] == "dist-l1")["role"] = "signal"
    folder = service.workspace.root / "projects" / p.id
    (folder / "project.json").write_bytes(json_bytes(old))
    legacy, sha = service.workspace.read(p.id)
    assert service.project("status", p.id)["model_sha256"] == sha
    assert service.revision(p.id)["history"][0]["sha256"] == sha
    for scope in ("all", "connectivity", "electrical"):
        failure = rules(service.validate(p.id, scope))["POTENTIAL_ROLE_MISMATCH"]
        assert failure["status"] == "FAIL"
        assert failure["objects"] == ["dist-l1", "in-l1"]
    for operation in [
        lambda: edit(active, decision),
        lambda: service.numbering(p.id, sha),
        lambda: service.numbering(p.id, sha, ids=["s-panel"]),
        lambda: service.drawing(p.id, "plan"),
        lambda: service.drawing(p.id, "build", "bad", sha),
    ]:
        with pytest.raises(ValueError, match="POTENTIAL_ROLE_MISMATCH"):
            operation()
        assert service.workspace.read(p.id)[1] == sha
    assert not (folder / "builds").exists()
    fixed = edit(active, replace(legacy, "ports", "dist-l1", role="line"))
    with pytest.raises(ValueError, match="POTENTIAL_ROLE_MISMATCH"):
        service.revision(p.id, "restore", sha, fixed["model_sha256"])
    assert service.workspace.read(p.id)[1] == fixed["model_sha256"]


def test_validate_all_binds_readback_without_qualification(active):
    service, _, state = active
    p, sha = service.workspace.read(state["id"])
    assert rules(service.validate(p.id))["DRAWING_READBACK"]["status"] == "NOT_RUN"
    build = service.drawing(p.id, "build", "current", sha)
    report = service.validate(p.id, "all", "current")
    assert report["manifest_sha256"] == digest(
        (Path(build["path"]) / "manifest.json").read_bytes()
    )
    assert report["status"] == "FAIL"
    checks = rules(report)
    assert checks["DRAWING_READBACK"]["status"] == "PASS"
    assert checks["DOCUMENT_IDENTIFICATION"]["status"] == "PASS"
    assert checks["ENGINEERING_EVIDENCE"]["status"] == "FAIL"
    assert checks["PROTECTION_AND_SIZING"]["status"] == "NOT_RUN"
    assert checks["PROTECTIVE_BONDING_DRAWN_PATH"]["status"] == "NOT_RUN"
    assert report["conformity"] == "NOT_ASSESSED"
    service.numbering(p.id, sha)
    with pytest.raises(ValueError, match="BUILD_REVISION_MISMATCH"):
        service.validate(p.id, "all", "current")


@pytest.mark.parametrize(("origins", "status"), [((), "NOT_RUN"), (("a", "b"), "PASS")])
def test_explicit_pe_roots_cover_separate_networks(origins, status):
    data = dict(
        id="bonding",
        title="PE fixture",
        document="TEST",
        issue_date="2026-01-01",
        sources=[
            dict(id="s", kind="synthetic", title="Synthetic fixture", reference="test")
        ],
        functions=[dict(id="bond", family="pe", title="PE fixture", source="s")],
        potentials=[dict(id="pe", label="PE", role="pe", source="s")],
        nets=[],
        devices=[],
        ports=[],
        wires=[],
    )
    for line in origins or ("a",):
        data["nets"].append(dict(id=line, potential="pe", source="s"))
        for kind in ("supply", "motor"):
            key = f"{kind}-{line}"
            data["devices"].append(
                dict(id=key, tag=key, kind=kind, enclosure="main", source="s")
            )
            data["ports"].append(
                dict(
                    id=key,
                    device=key,
                    label="PE",
                    role="pe",
                    source="s",
                    pe_origin=kind == "supply" and line in origins,
                )
            )
        data["wires"].append(
            dict(
                id=line,
                net=line,
                a=f"supply-{line}",
                b=f"motor-{line}",
                function="bond",
                source="s",
            )
        )
    report = rules(assess(Project.model_validate_json(json_bytes(data))))
    assert "PROTECTIVE_BONDING_APPLICABILITY" not in report
    assert report["PROTECTIVE_BONDING_MODEL_PATH"]["status"] == status


@pytest.mark.parametrize("op", ["motor_feeder", "drive_branch"])
def test_template_rejects_duplicate_phase_under_different_ids(active, op):
    p, _ = active[0].workspace.read(active[2]["id"])
    feed = dict(
        id="branch",
        title="Branch",
        source="demo",
        enclosure="main",
        line_ports=["src-l1", "src-l2", "src-l3"],
        pe_port="src-pe",
        motor_tag="M2",
    )
    if op == "motor_feeder":
        feed.update(breaker_tag="Q2", controller_tag="K2")
    else:
        feed.update(protection_tag="Q2", drive_tag="D2", kind="vfd")
    with pytest.raises(ValueError, match="DUPLICATE_FEED_PHASE l1, l2, l3"):
        edit(
            active,
            replace(p, "potentials", "l1", phase="L1"),
            replace(p, "potentials", "l2", phase="l1"),
            dict(op=op, request=feed),
        )


def test_readback_alone_does_not_prove_document_identity(active, monkeypatch):
    from panodraw_mcp import document

    service, _, state = active
    p, sha = service.workspace.read(state["id"])
    fit = document.fit
    monkeypatch.setattr(
        document,
        "fit",
        lambda value, *args: "MISSING" if value == p.document else fit(value, *args),
    )
    service.drawing(p.id, "build", "missing", sha)
    report = service.validate(p.id, "iec", "missing")
    assert report["artifact_verified"]
    assert report["status"] == report["evaluated_status"] == "FAIL"
    failure = rules(report)["DOCUMENT_IDENTIFICATION"]
    assert failure["status"] == "FAIL" and "sheet/1" in failure["objects"]
