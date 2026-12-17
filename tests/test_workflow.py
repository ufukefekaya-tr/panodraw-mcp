import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import ezdxf
import pytest
from conftest import demo
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from panodraw_mcp.model import Project
from panodraw_mcp.scene import make_scene
from panodraw_mcp.store import file_digest, json_bytes


def test_build_determinism_and_verified_revision(active):
    s, call, status = active
    payload = dict(project_id="demo-panel", expected_sha256=status["model_sha256"])
    first = call("numbering", **payload)
    payload["expected_sha256"] = first["model_sha256"]
    a = call("drawing", **payload, operation="build", build_id="first")
    b = call("drawing", **payload, operation="build", build_id="second")
    assert a["artifacts"] == b["artifacts"]
    assert a["profiles"] == b["profiles"]
    assert a["profiles"]["TECHNICAL"]["wires"] == 18
    assert a["profiles"]["TECHNICAL"]["pdf_links"] > 0
    assert set(a["profiles"]) == {"TECHNICAL"}
    assert set(call("drawing", project_id="demo-panel")["profiles"]) == {"TECHNICAL"}
    assert all(not path.startswith("SIMPLE/") for path in a["artifacts"])
    assert call("verify", project_id="demo-panel", build_id="first")["current"]
    assert (
        call("connectivity", project_id="demo-panel", start="s-out", end="di")["path"][
            1
        ]["link"]
        == "term-1"
    )
    with pytest.raises(FileExistsError):
        call("drawing", **payload, operation="build", build_id="first")
    p, _ = s.workspace.read("demo-panel")
    assert {w.id: w.number for w in p.wires}["p-field"] == "101"
    plc = next(d for d in p.devices if d.id == "plc").model_dump()
    changed = call(
        "design",
        **payload,
        commands=[
            {"op": "upsert", "table": "devices", "record": {**plc, "tag": "PLC-2"}}
        ],
    )
    assert call("verify", project_id="demo-panel", build_id="first")["current"] is False
    diff = call(
        "revision",
        project_id="demo-panel",
        operation="diff",
        older_sha256=payload["expected_sha256"],
    )
    assert diff["changes"]["devices"]["changed"] == ["plc"]
    restored = call(
        "revision",
        project_id="demo-panel",
        operation="restore",
        older_sha256=payload["expected_sha256"],
        expected_sha256=changed["model_sha256"],
    )
    assert restored["revision"] == changed["revision"] + 1
    assert [r.number for r in s.workspace.read("demo-panel")[0].wires] == [
        r.number for r in p.wires
    ]


@pytest.mark.parametrize(
    ("table", "identity", "patch", "reason"),
    [
        ("channels", "di-0", {"terminal": "absent"}, "UNKNOWN_REFERENCE"),
        ("wires", "s-field", {"cable": "absent"}, "UNKNOWN_REFERENCE"),
        ("wires", "s-field", {"core": "absent"}, "UNKNOWN_REFERENCE"),
        ("channels", "di-0", {"id": "duplicate-di"}, "DUPLICATE channel port"),
    ],
)
def test_invalid_reference_never_committed(active, table, identity, patch, reason):
    s, call, status = active
    p, sha = s.workspace.read("demo-panel")
    record = next(r for r in getattr(p, table) if r.id == identity).model_dump(
        mode="json"
    )
    record.update(patch)
    with pytest.raises(ValueError, match=reason):
        call(
            "design",
            project_id="demo-panel",
            expected_sha256=sha,
            commands=[{"op": "upsert", "table": table, "record": record}],
        )
    assert s.workspace.read("demo-panel")[1] == status["model_sha256"]
    assert not (s.workspace.root / "projects/demo-panel/builds").exists()


def test_readonly_status_and_stale_write(active):
    s, call, status = active
    s2 = call(
        "numbering", project_id="demo-panel", expected_sha256=status["model_sha256"]
    )

    def snapshot():
        return {f: file_digest(f) for f in s.workspace.root.rglob("*") if f.is_file()}

    before = snapshot()
    assert call("validate", project_id="demo-panel", scope="all")["status"] == "FAIL"
    assert (
        call("validate", project_id="demo-panel", scope="safety")["status"] == "NOT_RUN"
    )
    assert snapshot() == before
    with pytest.raises(ValueError, match="STALE_MODEL"):
        call(
            "numbering", project_id="demo-panel", expected_sha256=status["model_sha256"]
        )
    assert s.workspace.read("demo-panel")[1] == s2["model_sha256"]


def test_failed_build_keeps_good_output(active, monkeypatch):
    _, call, status = active
    payload = dict(
        project_id="demo-panel",
        expected_sha256=status["model_sha256"],
        operation="build",
    )
    result = call("drawing", **payload, build_id="good")
    folder = Path(result["path"])
    good = file_digest(folder / "manifest.json")
    from panodraw_mcp import output

    def fail(path, page):
        raise OSError("simulated disk failure")

    monkeypatch.setattr(output, "make_dxf", fail)
    with pytest.raises(OSError, match="simulated"):
        call("drawing", **payload, build_id="broken")
    assert list(folder.parent.iterdir()) == [folder]
    assert file_digest(folder / "manifest.json") == good


def test_geometry_mutation_even_if_manifest_rehashed(active):
    _, call, status = active
    result = call(
        "drawing",
        project_id="demo-panel",
        expected_sha256=status["model_sha256"],
        operation="build",
        build_id="verify",
    )
    folder = Path(result["path"])
    name = "TECHNICAL/sheet-0001.dxf"
    doc = ezdxf.readfile(folder / name)
    line = next(e for e in doc.modelspace() if e.dxf.layer == "PD_WIRES")
    line.dxf.end = (1, 1, 0)
    doc.saveas(folder / name)
    manifest = json.loads((folder / "manifest.json").read_bytes())
    manifest["artifacts"][name] = file_digest(folder / name)
    (folder / "manifest.json").write_bytes(json_bytes(manifest))
    with pytest.raises(ValueError, match="DXF_CONDUCTOR_MISMATCH"):
        call("verify", project_id="demo-panel", build_id="verify")


@pytest.mark.parametrize("pages", [8, 9, 32, 100, 250])
def test_no_fixed_sheet_limit(pages):
    n = 6 * pages
    records = dict(
        id="bulk",
        title="Synthetic scale test",
        document="TEST",
        issue_date="2026-06-01",
    )
    records["sources"] = [
        dict(id="s", title="Fixture", kind="synthetic", reference="tests")
    ]
    records["devices"] = [
        dict(id="device", kind="boundary", tag="B1", enclosure="e", source="s")
    ]
    records["ports"] = [
        dict(id=f"p-{k}", device="device", label=f"P{k}", source="s")
        for k in range(n + 1)
    ]
    records["potentials"] = [dict(id="p", label="Signal", role="signal", source="s")]
    records["nets"] = [dict(id="n", potential="p", source="s")]
    records["functions"] = [dict(id="f", title="Wiring", family="wiring", source="s")]
    records["wires"] = [
        dict(
            id=f"w-{k:05}",
            net="n",
            function="f",
            a=f"p-{k}",
            b=f"p-{k + 1}",
            source="s",
        )
        for k in range(n)
    ]
    p = Project.model_validate_json(json_bytes(records))
    plan = make_scene(p, "TECHNICAL")
    assert len(plan) == pages
    assert sum(s.kind == "wire" for page in plan for s in page.strokes) == n
    if pages == 8:
        from panodraw_mcp.output import inspect_layout

        for paper in ("A0", "A1", "A2", "A3", "A4"):
            variant = p.model_copy(
                update={"profile": p.profile.model_copy(update={"paper": paper})}
            )
            inspect_layout(make_scene(variant, "TECHNICAL"))


def test_stdio_from_unrelated_cwd_and_after_restart(tmp_path):
    code = StdioServerParameters(
        command=sys.executable,
        args=["-m", "panodraw_mcp.server", "--workspace", str(tmp_path / "data")],
        cwd=str(tmp_path),
        env={**os.environ, "PYTHONUTF8": "1"},
    )

    async def transaction(mode):
        async with (
            stdio_client(code) as (read, write),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            tools = {tool.name for tool in (await session.list_tools()).tools}
            assert {"project", "drawing", "verify", "review"} <= tools
            result = await session.call_tool(
                "project",
                {
                    "operation": mode,
                    "project_id": "mcp",
                    "title": "MCP demo",
                    "document": "MCP-01",
                },
            )
            assert not result.isError, result
            response = result.structuredContent
            if mode == "create":
                result = await session.call_tool(
                    "design",
                    {
                        "project_id": "mcp",
                        "expected_sha256": response["model_sha256"],
                        "commands": demo.requests(),
                    },
                )
                assert not result.isError, result
                return result.structuredContent
            return response

    a = asyncio.run(transaction("create"))
    b = asyncio.run(transaction("status"))
    assert a["model_sha256"] == b["model_sha256"]
    assert b["counts"]["wires"] == 18


def test_cli_missing_release_check_cannot_exit_success(active):
    s, _, _ = active
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "panodraw_mcp.cli",
            "--workspace",
            str(s.workspace.root),
            "validate",
            "--json",
            '{"project_id":"demo-panel","scope":"release"}',
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 2
    assert json.loads(result.stdout)["status"] == "NOT_RUN"
