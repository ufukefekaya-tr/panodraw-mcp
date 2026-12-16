"""JSON CLI for the same service exposed over MCP."""

from __future__ import annotations

import argparse
import inspect
import json
import os
import sys
from pathlib import Path
from typing import get_type_hints

from filelock import Timeout
from pydantic import ConfigDict, create_model

from .service import Panodraw
from .store import Workspace

TOOLS = {
    "project": "Create, list and inspect projects, or inspect the canonical JSON schema.",
    "requirements": "Read recorded decisions and open technical inputs.",
    "catalog": "Search the installed functional templates.",
    "design": "Apply source-bound commands in one revision-checked transaction.",
    "connectivity": "Read actual model connections or trace a path.",
    "calculate": "Estimate motor input current from explicit parameters.",
    "numbering": "Assign identifiers to conductors and selected equipment.",
    "validate": "Run scoped model checks without writing any files.",
    "drawing": "Plan TECHNICAL sheets or build a TECHNICAL-only review package in a new directory.",
    "reports": "Read a paginated schedule from the current model.",
    "revision": "Read revision history, compare or restore as a new revision.",
    "review": "Track a draft goal, two attested independent reviews, RED findings and retests.",
    "verify": "Read the archived PDF and DXF and verify them against the revision.",
}


def workspace_default() -> str:
    return os.environ.get("PANODRAW_WORKSPACE", str(Path.home() / "Panodraw"))


def start_parser(description: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument(
        "--workspace",
        type=Path,
        default=workspace_default(),
        help="Project data directory",
    )
    return parser


def invoke(service: Panodraw, name: str, request: bytes) -> dict:
    func = getattr(service, name)
    fields = {}
    hints = get_type_hints(func, include_extras=True)
    for key, p in inspect.signature(func).parameters.items():
        fields[key] = (
            hints[key],
            ... if p.default is inspect.Parameter.empty else p.default,
        )
    model = create_model(
        "Request", __config__=ConfigDict(extra="forbid", strict=True), **fields
    )
    values = model.model_validate_json(request)
    return func(**{name: getattr(values, name) for name in fields})


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = start_parser("Panodraw electrical schematic tools")
    subs = parser.add_subparsers(dest="tool", required=True)
    for name, description in TOOLS.items():
        tool = subs.add_parser(name, help=description, description=description)
        payload = tool.add_mutually_exclusive_group()
        payload.add_argument("--json", default=None, help="JSON tool arguments")
        payload.add_argument(
            "--input", type=Path, help="UTF-8 JSON file. Pipe to stdin using --stdin."
        )
        payload.add_argument(
            "--stdin", action="store_true", help="Read JSON from stdin"
        )
    args = parser.parse_args()
    try:
        request = (
            sys.stdin.buffer.read()
            if args.stdin
            else args.input.read_text("utf-8-sig").encode()
            if args.input
            else (args.json or "{}").encode()
        )
        result = invoke(Panodraw(Workspace(args.workspace)), args.tool, request)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if result.get("status") in {"FAIL", "NOT_RUN"}:
            raise SystemExit(2)
    except (OSError, ValueError, RuntimeError, Timeout) as e:
        print(json.dumps({"status": "FAIL", "error": str(e)}, ensure_ascii=False))
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
