import importlib.util
from pathlib import Path

import pytest

from panodraw_mcp.cli import invoke
from panodraw_mcp.service import Panodraw
from panodraw_mcp.store import Workspace, json_bytes

MODULE = importlib.util.spec_from_file_location(
    "example_demo", Path(__file__).parents[1] / "examples" / "demo.py"
)
demo = importlib.util.module_from_spec(MODULE)
MODULE.loader.exec_module(demo)


@pytest.fixture
def active(tmp_path):
    service = Panodraw(Workspace(tmp_path))

    def call(name, **data):
        return invoke(service, name, json_bytes(data))

    status = call(
        "project",
        operation="create",
        project_id="demo-panel",
        title="Makine şeması",
        document="EX-02",
        issue_date="2026-01-01",
        profile={"language": "tr"},
    )
    status = call(
        "design",
        project_id="demo-panel",
        expected_sha256=status["model_sha256"],
        commands=demo.requests(),
    )
    return service, call, status
