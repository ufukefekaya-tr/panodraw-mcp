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
            "Discover parts with catalog query. Request terminals with catalog part alone. "
            "A matching local document identifies a catalog edition only. "
            "Never infer the installed device, wire assignments or project approval. "
            "For a new design use project_version v2. Structure the user's request as an intent. "
            "For direct starting, record the direct_start intent and sourced answers. "
            "Use the direct_start/v1 catalog schema with design op direct_start only "
            "for confirmed three-phase hardwired starters with DC control. "
            "Never choose protection, voltages or safety functions from free text alone. "
            "After expanding the starter, use numbering for unnumbered wires, "
            "then validate connectivity and inspect the exported technical sheets. "
            "Check project evidence for source files, pin bindings, migration gaps and proposals. "
            "Read terminal_conflicts in project evidence before relying on terminal captions. "
            "Separate model conflicts from archive conflicts. Never infer a connection or rating from a label. "
            "Byte matches never establish engineering approval. Never wire proposed interfaces or open pins by inference. "
            "Preview functions with requirements(propose), then use design op request with the source. "
            "Group unanswered questions for the user, persist only provided answers with design op answers. "
            "Set confirmed only for explicitly confirmed answers. Mark incomplete answers deferred. "
            "Recorded answers never authorize wiring or replace manufacturer evidence. "
            "Record user decisions and evidence before applying electrical commands. Ask the user for "
            "missing technical values. Keep functional labels separate from manufacturer pin data. "
            "Omit PLC addresses without a user_decision or manufacturer source. Omit port capacities "
            "without manufacturer documentation. Never relabel a synthetic source to pass these checks. "
            "Use the current model hash for every change and every build. Use drawing to produce "
            "engineering review drafts and verify to check exported files. Inspect terminal_plan. "
            "Report missing terminal definitions and open sides. Never infer unprovided terminals. "
            "Share project_pdf first. It combines diagrams, terminal plans and schedules. "
            "On linked sheets select a terminal to see its row and select the row tag to return. "
            "Include the separate terminal plan when present. Use reports "
            "with name terminals for the actual internal and external connections. "
            "Read verify.checks and validate(scope=iec, build_id=...) for open PE paths. "
            "When a PE path fails, report the affected ports, terminals and wire numbers. "
            "Never infer an internal bridge from matching labels. Verify PASS is output "
            "integrity only. For a visual quality goal, start or resume review, submit the exact "
            "verified manifest and inspect validate_all. Every acceptance requires separate "
            "electrical and visual invocations attested by the external review launcher for "
            "one challenge, including each TECHNICAL PDF page, DXF and PNG. Report missing "
            "trust or evidence as PENDING. Use functional diagrams and require_functional_controls "
            "for requested IEC-style control depictions. When RED is "
            "recorded, keep the goal open, address its findings and request individual retests. "
            "After three rejections provide a root cause review in candidate.architecture. "
            "After five stop and escalate to the owner. Do not present a draft as accepted "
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
