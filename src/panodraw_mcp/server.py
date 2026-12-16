"""Local stdio server for tool-capable MCP clients."""

from pathlib import Path

from mcp.server.fastmcp import FastMCP

from .cli import TOOLS, start_parser
from .service import Panodraw
from .store import Workspace


def create_server(path: Path) -> FastMCP:
    service = Panodraw(Workspace(path))
    server = FastMCP(
        "panodraw",
        instructions=(
            "Create or resume a project by id. Use project schema and catalog for the input contract. "
            "Record user decisions and evidence before applying electrical commands. Ask the user for "
            "missing technical values. Keep functional labels separate from manufacturer pin data. "
            "Use the current model hash for every change and every build. Use drawing to produce "
            "engineering review drafts and verify to check exported files. Verify PASS is output "
            "integrity only. For a visual quality goal, start or resume review, submit the exact "
            "verified manifest and obtain an independent PDF and DXF review. Match the review goal "
            "to the requested scope. Use all_sheets for whole-package review and open every PDF "
            "and DXF sheet in both profiles. Use functional diagrams and require_functional_controls "
            "for requested IEC-style control depictions. When RED is "
            "recorded, keep the goal open, act on its findings, submit a new candidate and "
            "request individual retests. Do not close a goal or present the draft as accepted "
            "until review returns ACCEPTED_REVIEW_DRAFT for the current model. Never claim "
            "manufacturing approval."
        ),
    )
    for name, description in TOOLS.items():
        server.add_tool(getattr(service, name), name=name, description=description)
    return server


def main() -> None:
    args = start_parser("Panodraw local MCP server").parse_args()
    create_server(args.workspace).run(transport="stdio")


if __name__ == "__main__":
    main()
