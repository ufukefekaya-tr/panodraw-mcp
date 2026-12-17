"""Independent-review invariants at the public tool boundary."""

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from PIL import Image, ImageDraw

from panodraw_mcp import attestation as auth
from panodraw_mcp.review import Decision
from panodraw_mcp.store import digest


def submit_demo(active):
    service, cli, project = active
    pid = project["id"]

    def call(**data):
        return cli("review", project_id=pid, **data)

    build = cli(
        "drawing",
        project_id=pid,
        operation="build",
        build_id="one",
        expected_sha256=project["model_sha256"],
    )
    manifest = cli("verify", project_id=pid, build_id="one")["manifest_sha256"]
    state = call(operation="start", goal={"id": "fresh", "objective": "All sheets"})
    candidate = dict(build_id="one", manifest_sha256=manifest, designer="Draft Team")
    pending = call(
        operation="submit",
        expected_state_sha256=state["state_sha256"],
        candidate=candidate,
    )
    return call, candidate, pending, build


def test_duplicate_submission_and_unsigned_approval_blocked(active):
    call, candidate, pending, build = submit_demo(active)
    state = pending["state_sha256"]
    with pytest.raises(ValueError, match="REVIEW_CANDIDATE_ALREADY_PENDING"):
        call(operation="submit", expected_state_sha256=state, candidate=candidate)
    assert pending["goal"]["coverage"] == "all_sheets"
    pages = [
        dict(
            profile="TECHNICAL",
            page=i,
            pdf_sha256=build["artifacts"]["TECHNICAL/drawing.pdf"],
            dxf_sha256=build["artifacts"][f"TECHNICAL/sheet-{i:04}.dxf"],
        )
        for i in range(1, build["profiles"]["TECHNICAL"]["pages"] + 1)
    ]
    for reviewer in ["Draft  Team", "Draft\u00a0Team", "Another person"]:
        with pytest.raises(
            ValueError,
            match="REVIEW_ATTESTATION_REQUIRED|INDEPENDENT_REVIEWER_REQUIRED",
        ):
            call(
                operation="decide",
                expected_state_sha256=state,
                decision=dict(
                    reviewer=reviewer,
                    verdict="ACCEPT",
                    opened=pages,
                    manifest_sha256=candidate["manifest_sha256"],
                ),
            )
    assert call()["state_sha256"] == state


@pytest.fixture
def issuer(monkeypatch):
    # Test-only authority. No key or keyfile in the package or review workspace.
    private = Ed25519PrivateKey.generate()
    monkeypatch.setattr(auth, "authority_key", private.public_key().public_bytes_raw)
    return private


@pytest.fixture
def small(active):
    service, cli, _ = active
    p = cli(
        "project",
        operation="create",
        project_id="pair",
        title="Test only",
        document="T-01",
        issue_date="2026-01-01",
    )

    def add(table, item, **attrs):
        return dict(
            op="upsert", table=table, record=dict(id=item, source="doc", **attrs)
        )

    p = cli(
        "design",
        project_id=p["id"],
        expected_sha256=p["model_sha256"],
        commands=[
            dict(
                op="upsert",
                table="sources",
                record=dict(
                    id="doc",
                    kind="manufacturer",
                    title="Fixture",
                    reference="Test only",
                    document_sha256=digest(b"test"),
                ),
            ),
            add("devices", "src", tag="X1", kind="boundary", enclosure="panel"),
            add("devices", "dst", tag="X2", kind="boundary", enclosure="panel"),
            add(
                "ports",
                "a",
                device="src",
                label="1",
                physical_pin="1",
                pin_source="doc",
            ),
            add(
                "ports",
                "b",
                device="dst",
                label="2",
                physical_pin="2",
                pin_source="doc",
            ),
            add("functions", "f", family="signal", title="Signal link"),
            add("potentials", "signal", role="signal", label="Signal"),
            add("nets", "n", potential="signal"),
            add("wires", "w", net="n", function="f", number="101", a="a", b="b"),
        ],
    )
    return service, cli, p


def seal(issuer, data):
    decision = Decision.model_validate(data)
    msg = auth.signed_message(
        decision.attestation, decision.model_dump(mode="json", exclude={"attestation"})
    )
    data["attestation"]["signature"] = issuer.sign(msg).hex()
    return data


def vote(active, issuer, pending, build, role, **changes):
    service, _, p = active
    challenge = pending["challenge"]
    folder = service.workspace.inside(
        "projects", p["id"], "review-evidence", challenge["nonce"], role
    )
    folder.mkdir(parents=True, exist_ok=True)
    opened = []
    pdf = (
        service.workspace.build_path(p["id"], challenge["build_id"])
        / "TECHNICAL/drawing.pdf"
    ).read_bytes()
    for i in range(1, challenge["sheets"] + 1):
        png = folder / f"sheet-{i:04}.png"
        image = auth.render_review_page(pdf, i, 100)
        image.save(png)
        opened.append(
            dict(
                profile="TECHNICAL",
                page=i,
                pdf_sha256=build["artifacts"]["TECHNICAL/drawing.pdf"],
                dxf_sha256=build["artifacts"][f"TECHNICAL/sheet-{i:04}.dxf"],
                png_sha256=digest(png.read_bytes()),
            )
        )
    proof = dict(
        authority_sha256=digest(issuer.public_key().public_bytes_raw()),
        challenge_sha256=pending["challenge_sha256"],
        role=role,
        designer_agent_id="drafter",
        designer_invocation_id="draft-run",
        agent_id="agent-" + role,
        invocation_id="run-" + role,
        isolation_id="sandbox-" + role,
        task_id="task-" + role,
        receipt_id="receipt-" + role,
        prompt_sha256=digest(role.encode()),
        started_utc=auth.utc_now(),
        completed_utc=auth.utc_now(),
        viewer="Test",
        dpi=100,
        observations={
            k: dict(result="PASS", detail="Test only") for k in auth.TOPICS[role]
        },
        signature="0" * 128,
    )
    proof.update(changes)
    data = dict(
        attestation=proof,
        reviewer="reviewer-" + role,
        verdict="ACCEPT",
        opened=opened,
        manifest_sha256=pending["manifest_sha256"],
    )
    return seal(issuer, data), folder / "sheet-0001.png"


def decide(call, pending, data):
    return call(
        operation="decide", expected_state_sha256=pending["state_sha256"], decision=data
    )


def test_same_os_distinct_runs_and_live_evidence(small, issuer, monkeypatch):
    service, _, p = small
    call, _, pending, build = submit_demo(small)
    assert not pending["validate_all"]["mandatory_blockers"], pending["validate_all"]
    assert pending["validate_all"]["status"] == "NOT_RUN"
    a, _ = vote(small, issuer, pending, build, "electrical")
    b, png = vote(small, issuer, pending, build, "visual")
    first = decide(call, pending, a)
    assert first["status"] == "PENDING"
    assert first["challenge"] == pending["challenge"]
    assert "reviewer-electrical" not in str(call())
    with pytest.raises(ValueError, match="INDEPENDENT_REVIEW"):
        decide(call, first, a)
    original = png.read_bytes()
    png.unlink()
    with pytest.raises(ValueError, match="REVIEW_PNG_MISSING"):
        decide(call, first, b)
    png.write_bytes(original)
    accepted = decide(call, first, b)
    assert accepted["status"] == "ACCEPTED_REVIEW_DRAFT"
    assert accepted["conformity"] == "NOT_ASSESSED"
    assert not accepted["engineering_approval"] and not accepted["construction_release"]
    assert service.verify(p["id"], "one")["review"]["status"] == accepted["status"]
    png.write_bytes(b"changed")
    assert call()["status"] == "PENDING"
    png.write_bytes(original)
    with monkeypatch.context() as patch:
        patch.setattr(auth, "authority_key", lambda: None)
        assert call()["reason"] == "TRUST_ROOT_UNAVAILABLE"
    followup = call(
        operation="start",
        expected_state_sha256=accepted["state_sha256"],
        goal={"id": "second", "objective": "New scope"},
    )
    assert followup["prior_goals"] == ["fresh"]
    assert followup["status"] == "AWAITING_CANDIDATE"


def test_bad_authority_missing_topics_and_changed_payload(small, issuer, monkeypatch):
    call, _, pending, build = submit_demo(small)
    data, _ = vote(small, issuer, pending, build, "visual")
    with monkeypatch.context() as patch:
        patch.setattr(auth, "authority_key", lambda: None)
        with pytest.raises(ValueError, match="TRUST_ROOT_UNAVAILABLE"):
            decide(call, pending, data)
        assert call()["reason"] == "TRUST_ROOT_UNAVAILABLE"
    data["reviewer"] = "Changed"
    with pytest.raises(ValueError, match="REVIEW_SIGNATURE_INVALID"):
        decide(call, pending, data)
    data["attestation"]["observations"]["symbol_identity"]["result"] = "NOT_APPLICABLE"
    with pytest.raises(ValueError, match="REVIEW_CHECKLIST_INCOMPLETE"):
        decide(call, pending, seal(issuer, data))
    for attr, value in {
        "designer_agent_id": "agent-visual",
        "designer_invocation_id": "run-visual",
        "authority_sha256": "0" * 64,
        "challenge_sha256": "0" * 64,
    }.items():
        data, _ = vote(small, issuer, pending, build, "visual", **{attr: value})
        with pytest.raises(ValueError, match="REVIEW_INVOCATION_MISMATCH"):
            decide(call, pending, data)
    assert call()["state_sha256"] == pending["state_sha256"]


def test_different_role_same_invocation_or_receipt_fails(small, issuer):
    call, _, pending, build = submit_demo(small)
    a, _ = vote(small, issuer, pending, build, "electrical")
    first = decide(call, pending, a)
    for attr in ("invocation_id", "agent_id", "receipt_id", "isolation_id", "task_id"):
        b, _ = vote(
            small, issuer, pending, build, "visual", **{attr: a["attestation"][attr]}
        )
        with pytest.raises(ValueError, match="INDEPENDENT_REVIEW_INVOCATIONS_REQUIRED"):
            decide(call, first, b)
    assert call()["state_sha256"] == first["state_sha256"]


def test_rejections_require_root_cause_then_escalate(small):
    service, cli, p = small
    call, candidate, state, package = submit_demo(small)
    pid = p["id"]
    for attempt in range(1, 6):
        evidence = dict(
            profile="TECHNICAL",
            page=1,
            pdf_sha256=package["artifacts"]["TECHNICAL/drawing.pdf"],
            dxf_sha256=package["artifacts"]["TECHNICAL/sheet-0001.dxf"],
        )
        objection = dict(
            id="finding-" + str(attempt),
            severity="major",
            description="Unresolved identification",
            acceptance="Resolve device ID",
            geometry_required=False,
            evidence=evidence,
        )
        rejection = dict(
            reviewer="inspector",
            verdict="RED",
            manifest_sha256=candidate["manifest_sha256"],
            opened=[evidence],
            findings=[objection],
        )
        state = decide(call, state, rejection)
        assert (
            state["rejection_count"] == attempt
            and len(state["open_findings"]) == attempt
        )
        assert state == call()

        def submit(candidate, state=state):
            return call(
                operation="submit",
                candidate=candidate,
                expected_state_sha256=state["state_sha256"],
            )

        if attempt == 5:
            assert state["status"] == "OWNER_DECISION_REQUIRED"
            with pytest.raises(ValueError, match="REVIEW_OWNER_ESCALATION_REQUIRED"):
                submit(candidate)
            with pytest.raises(ValueError, match="REVIEW_GOAL_IS_STILL_OPEN"):
                call(
                    operation="start",
                    goal={"id": "new", "objective": "Another goal"},
                    expected_state_sha256=state["state_sha256"],
                )
            assert call() == state
            break
        project, sha = service.workspace.read(pid)
        revised = cli(
            "design",
            project_id=pid,
            expected_sha256=sha,
            commands=[
                dict(
                    op="upsert",
                    table="devices",
                    record={
                        **project.devices[0].model_dump(mode="json"),
                        "tag": f"B{attempt}",
                    },
                )
            ],
        )
        build_id = f"attempt-{attempt + 1}"
        package = cli(
            "drawing",
            project_id=pid,
            operation="build",
            expected_sha256=revised["model_sha256"],
            build_id=build_id,
        )
        candidate = dict(
            designer="draft team",
            build_id=build_id,
            manifest_sha256=cli("verify", project_id=pid, build_id=build_id)[
                "manifest_sha256"
            ],
        )
        if attempt >= 3:
            assert state["status"] == "ARCHITECTURE_REVIEW_REQUIRED"
            with pytest.raises(ValueError, match="REVIEW_ARCHITECTURE_REQUIRED"):
                submit(candidate)
            report = dict(
                previous_manifest_sha256=state["manifest_sha256"],
                finding_ids=list(state["open_findings"]),
                root_cause="Device label selected from a stale mapping",
                design_change="Resolve display tag by stable ID",
                verification="Check the label at both endpoints",
            )
            for mismatch in (
                dict(previous_manifest_sha256="0" * 64),
                dict(finding_ids=["finding-1"]),
            ):
                with pytest.raises(
                    ValueError, match="REVIEW_ARCHITECTURE_SCOPE_MISMATCH"
                ):
                    submit(dict(candidate, architecture={**report, **mismatch}))
            candidate["architecture"] = report
        else:
            assert state["status"] == "REQUIRES_REVISION"
        state = submit(candidate)
        assert state["status"] == "PENDING"


def test_signed_votes_cannot_override_failed_validate_all(active, issuer):
    call, _, pending, build = submit_demo(active)
    assert pending["validate_all"]["status"] == "FAIL"
    assert "SOURCE_REVIEW_REQUIRED" in pending["validate_all"]["mandatory_blockers"]
    a, _ = vote(active, issuer, pending, build, "electrical")
    with pytest.raises(ValueError, match="REVIEW_MANDATORY_CHECKS_FAILED"):
        decide(call, pending, a)


@pytest.mark.parametrize("tamper", ["unrelated", "pixel", "transparency"])
def test_valid_signature_cannot_substitute_a_different_picture(small, issuer, tamper):
    call, _, pending, build = submit_demo(small)
    data, png = vote(small, issuer, pending, build, "visual")
    with Image.open(png) as original:
        img = original.copy()
    if tamper == "unrelated":
        img = Image.new("L", img.size, 255)
        ImageDraw.Draw(img).line((100, 200, 1200, 200), fill=0, width=5)
    elif tamper == "transparency":
        img.info["transparency"] = 0
    else:
        img.putpixel((25, 30), 255 - img.getpixel((25, 30)))
    img.save(png)
    data["opened"][0]["png_sha256"] = digest(png.read_bytes())
    with pytest.raises(
        ValueError, match="REVIEW_PNG_CONTENT_MISMATCH|REVIEW_PNG_FORMAT_INVALID"
    ):
        decide(call, pending, seal(issuer, data))
    assert call()["state_sha256"] == pending["state_sha256"]


def test_no_duplicate_decoded_page_within_an_invocation(active, issuer):
    call, _, pending, build = submit_demo(active)
    a, first = vote(active, issuer, pending, build, "electrical")
    second = first.with_name("sheet-0002.png")
    with Image.open(first) as image:
        image.convert("RGB").save(second)
    first_hash = a["opened"][0]["png_sha256"]
    a["opened"][1]["png_sha256"] = digest(second.read_bytes())
    assert first_hash != a["opened"][1]["png_sha256"]
    with pytest.raises(ValueError, match="REVIEW_PNG_PAGE_REUSED"):
        decide(call, pending, seal(issuer, a))


def test_source_only_fix_requires_two_fresh_signed_retests(small, issuer):
    service, cli, p = small
    pid = p["id"]
    call, candidate, pending, build = submit_demo(small)
    original, _ = vote(small, issuer, pending, build, "visual")
    original["verdict"] = "RED"
    original["findings"] = [
        dict(
            id="source",
            severity="blocker",
            description="Missing page reference",
            acceptance="Page citation added",
            geometry_required=False,
            evidence=original["opened"][0],
        )
    ]
    rejected = decide(call, pending, seal(issuer, original))
    assert rejected["status"] == "REQUIRES_REVISION"
    model, sha = service.workspace.read(pid)
    updated = cli(
        "design",
        project_id=pid,
        expected_sha256=sha,
        commands=[
            dict(
                op="upsert",
                table="sources",
                record={**model.sources[0].model_dump(), "reference": "Test p.1"},
            )
        ],
    )
    fixed = cli(
        "drawing",
        project_id=pid,
        operation="build",
        build_id="fixed",
        expected_sha256=updated["model_sha256"],
    )
    assert (
        fixed["profiles"]["TECHNICAL"]["geometry_sha256"]
        == build["profiles"]["TECHNICAL"]["geometry_sha256"]
    )
    candidate.update(
        build_id="fixed",
        manifest_sha256=cli("verify", project_id=pid, build_id="fixed")[
            "manifest_sha256"
        ],
    )
    resumed = call(
        operation="submit",
        expected_state_sha256=rejected["state_sha256"],
        candidate=candidate,
    )
    assert resumed["challenge"]["nonce"] != pending["challenge"]["nonce"]
    a, _ = vote(small, issuer, resumed, fixed, "electrical")
    b, _ = vote(small, issuer, resumed, fixed, "visual")

    def tested(data):
        data["retests"] = [
            dict(
                finding_id="source",
                result="PASS",
                notes="Checked p.1",
                evidence=data["opened"][0],
            )
        ]
        return seal(issuer, data)

    first = decide(call, resumed, tested(a))
    assert "source" in first["open_findings"]
    with pytest.raises(ValueError, match="REVIEW_HAS_OPEN_FINDINGS"):
        decide(call, first, b)
    with pytest.raises(ValueError, match="REVIEW_INVOCATION_ALREADY_USED"):
        decide(call, first, tested(b))
    b["attestation"].update(invocation_id="new-run", receipt_id="new-receipt")
    ok = decide(call, first, tested(b))
    assert ok["status"] == "ACCEPTED_REVIEW_DRAFT"
    assert not ok["open_findings"]


def test_legacy_is_read_only_and_cannot_award_an_acceptance(small):
    service, cli, p = small
    pid = p["id"]
    legacy = service.workspace.inside("projects", pid, "review.json")
    before = b'{"goal":{"id":"old"},"rounds":[{"decision":{"verdict":"ACCEPT"}}]}'
    legacy.write_bytes(before)
    old = cli("review", project_id=pid)
    assert old["status"] == "LEGACY_UNVERIFIED"
    assert (
        cli("project", project_id=pid, operation="status")["review"]["status"]
        == "LEGACY_UNVERIFIED"
    )
    new = cli(
        "review",
        project_id=pid,
        operation="start",
        expected_state_sha256=old["state_sha256"],
        goal=dict(id="fresh", objective="Current engine"),
    )
    assert new["status"] == "AWAITING_CANDIDATE"
    assert new["legacy_sha256"] == old["state_sha256"]
    assert legacy.read_bytes() == before


def test_windows_pin_probes_individual_access_rights():
    from contextlib import nullcontext

    class Registry:
        HKEY_LOCAL_MACHINE = 42
        KEY_WOW64_64KEY = 256
        KEY_READ = 0x20019
        KEY_SET_VALUE = 2
        KEY_CREATE_SUB_KEY = 4
        REG_SZ = 1
        allowed = 0
        error = 5

        def OpenKey(self, root, path, reserved, flags):
            assert root == 42 and flags & 256
            if flags == self.KEY_READ | 256 or (
                flags == self.allowed | 256 and path.endswith("PanodrawMCP")
            ):
                return nullcontext(path)
            exc = PermissionError()
            exc.winerror = self.error
            raise exc

        def QueryValueEx(self, key, name):
            return "e" * 64, self.REG_SZ

    reg = Registry()
    assert auth._windows_pin(reg) == "e" * 64
    for bit in [reg.KEY_SET_VALUE, reg.KEY_CREATE_SUB_KEY, 0x10000, 0x40000, 0x80000]:
        reg.allowed = bit
        with pytest.raises(ValueError, match="TRUST_ROOT_WRITABLE"):
            auth._windows_pin(reg)
    reg.error = 123
    with pytest.raises(ValueError, match="TRUST_ROOT_ACCESS_UNVERIFIED"):
        auth._windows_pin(reg)
