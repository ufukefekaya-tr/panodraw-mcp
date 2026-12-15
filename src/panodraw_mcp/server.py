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
            "engineering review drafts and verify to check exported files. Never claim manufacturing approval."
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
