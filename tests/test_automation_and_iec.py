import importlib.util
import json
import sys
from pathlib import Path

import ezdxf
import pytest
from pypdf import PdfReader

from panodraw_mcp.cli import invoke
from panodraw_mcp.service import Panodraw
from panodraw_mcp.store import Workspace, json_bytes

spec = importlib.util.spec_from_file_location(
    "automation_demo", Path(__file__).parents[1] / "examples/automation_demo.py"
)
sys.modules.setdefault("demo", __import__("conftest").demo)
automation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(automation)


@pytest.fixture
def automation_project(tmp_path):
    service = Panodraw(Workspace(tmp_path))
    key = automation.PROJECT

    def call(tool, **payload):
        return invoke(service, tool, json_bytes({"project_id": key, **payload}))

    state = call(
        "project",
        operation="create",
        title="Drive network bench",
        document="QA-01",
        issue_date="2026-12-16",
    )
    state = call(
        "design", expected_sha256=state["model_sha256"], commands=automation.commands()
    )
    return service, call, state


def test_automation_drawings_count_copper_and_connector_links_separately(
    automation_project,
):
    service, call, state = automation_project
    sha = state["model_sha256"]
    state = call("numbering", expected_sha256=sha)
    assert (
        not {"control-lan", "ecat-first", "ecat-next", "servo-feedback"}
        & state["assigned"].keys()
    )
    built = call(
        "drawing",
        operation="build",
        build_id="new",
        expected_sha256=state["model_sha256"],
    )
    folder = Path(built["path"])
    assert (
        service.connectivity(automation.PROJECT, "plc-ecat", "vfd-d-ec-in")["connected"]
        is False
    )
    assert call("connectivity", start="plc-rs-d0", end="meter-rs-d0")["connected"]
    assert not call("connectivity", start="plc-rs-d0", end="meter-rs-d1")["connected"]
    view = "TECHNICAL"
    pdf = PdfReader(folder / view / "drawing.pdf")
    texts = "\n".join(page.extract_text() for page in pdf.pages)
    assert "EtherCAT" in texts and "Encoder" in texts
    assert "D1" in texts and "D0" in texts and "COMMON" in texts
    lines = [
        e
        for f in (folder / view).glob("*.dxf")
        for e in ezdxf.readfile(f).modelspace()
        if e.dxftype() == "LINE" and e.dxf.layer == "PD_LINKS"
    ]
    assert len(lines) == 4
    assert all(line.dxf.linetype == "PD_CABLE_LINK" for line in lines)
    assert built["profiles"][view]["wires"] == 36
    assert built["profiles"][view]["network_links"] == 4
    network = json.loads((folder / "lists/network.json").read_bytes())
    assert len(network) == 6
    assert sum(row["protocol"] == "rs485" for row in network) == 2
    report = call("validate", scope="iec", build_id="new")
    checks = {x["code"]: x["status"] for x in report["rules"]}
    assert report["status"] == report["evaluated_status"] == "NOT_RUN"
    assert report["conformity"] == "NOT_ASSESSED"
    assert checks["DOCUMENT_IDENTIFICATION"] == "PASS"
    assert checks["REFERENCE_AND_HYPERLINK_TARGET"] == "NOT_RUN"
    assert checks["PDF_LINK_DESTINATIONS"] == "PASS"
    assert checks["PROTECTIVE_BONDING_MODEL_PATH"] == "PASS"
    assert checks["PROTECTIVE_BONDING_DRAWN_PATH"] == "NOT_RUN"
    assert checks["INSTALLATION_AND_MEASURED_CONTINUITY"] == "NOT_RUN"


@pytest.mark.parametrize(
    ("kind", "code"),
    [
        ("swapped_ethercat", "NETWORK_INTERFACE_MISMATCH"),
        ("swapped_rs485", "MERGED_NETS|RS485_SEGMENT_MISMATCH"),
        ("label_on_link", "INVALID_CABLE_LINK_METADATA"),
        ("untracked_link", "NETWORK_SEGMENT_REQUIRED"),
    ],
)
def test_network_errors_keep_previous_revision(automation_project, kind, code):
    service, call, state = automation_project
    project, sha = service.workspace.read(automation.PROJECT)
    wires = {w.id: w.model_dump() for w in project.wires}
    if kind == "swapped_ethercat":
        changed = {**wires["ecat-next"], "a": "servo-d-ec-in", "b": "vfd-d-ec-out"}
    if kind == "swapped_rs485":
        changed = {**wires["serial-main-s2-1"], "b": "meter-rs-d0"}
    if kind == "label_on_link":
        changed = {**wires["ecat-first"], "number": "650"}
    commands = (
        [{"op": "remove", "table": "network_segments", "id": "ecat-first"}]
        if kind == "untracked_link"
        else [{"op": "upsert", "table": "wires", "record": changed}]
    )
    with pytest.raises(ValueError, match=code):
        call("design", expected_sha256=state["model_sha256"], commands=commands)
    assert sha == service.workspace.read(automation.PROJECT)[1]


def test_dead_pe_and_unicode_duplicate_reference_reported(automation_project):
    service, call, state = automation_project
    project, _ = service.workspace.read(automation.PROJECT)
    target = next(d for d in project.devices if d.id == "servo-d").model_dump()
    target["tag"] = "ＤＲＶ１"
    call(
        "design",
        expected_sha256=state["model_sha256"],
        commands=[
            {"op": "remove", "table": "wires", "id": "servo-drive-earth"},
            {"op": "upsert", "table": "devices", "record": target},
        ],
    )
    report = call("validate", scope="iec")
    checks = {r["code"]: r for r in report["rules"]}
    assert report["status"] == "FAIL"
    assert checks["REFERENCE_IDENTITY"]["status"] == "FAIL"
    assert checks["PROTECTIVE_BONDING_MODEL_PATH"]["objects"] == ["servo-d-PE"]
    assert checks["PROTECTIVE_BONDING_DRAWN_PATH"]["status"] == "NOT_RUN"
    assert checks["DOCUMENT_IDENTIFICATION"]["status"] == "NOT_RUN"
    assert checks["PAGE_FRAME_AND_LEGIBILITY"]["status"] == "NOT_RUN"
