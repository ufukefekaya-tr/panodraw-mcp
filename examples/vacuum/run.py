"""Run the synthetic machine end to end with the same calls as an MCP client."""

import argparse
import json
import runpy
from pathlib import Path

from panodraw_mcp.cli import invoke
from panodraw_mcp.service import Panodraw
from panodraw_mcp.store import Workspace, json_bytes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    args = parser.parse_args()
    cfg = runpy.run_path(str(Path(__file__).with_name("generate.py")))["finish"]()
    service = Panodraw(Workspace(args.workspace.resolve()))
    pid = cfg["create"]["project_id"]

    def call(tool, **params):
        return invoke(service, tool, json_bytes(dict(project_id=pid, **params)))

    result = invoke(service, "project", json_bytes(cfg["create"]))
    result = call(
        "design", expected_sha256=result["model_sha256"], commands=cfg["commands"]
    )
    result = call("numbering", expected_sha256=result["model_sha256"])
    build = call(
        "drawing",
        operation="build",
        build_id="technical-01",
        expected_sha256=result["model_sha256"],
    )
    check = call("verify", build_id=build["build_id"])
    validation = call("validate", scope="all", build_id=build["build_id"])
    print(
        json.dumps(
            {
                "path": build["path"],
                "pages": build["profiles"]["TECHNICAL"]["pages"],
                "terminal_plan": build["terminal_plan"],
                "manifest_sha256": check["manifest_sha256"],
                "file_integrity": check["status"],
                "unresolved": [
                    r["code"]
                    for r in validation["rules"]
                    if r["status"] in {"FAIL", "NOT_RUN"}
                ],
            },
            indent=2,
        )
    )
    if check["status"] != "PASS" or not check["current"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
