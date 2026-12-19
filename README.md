# Panodraw MCP

**Local ECAD automation for industrial control panels.**

Panodraw turns a versioned electrical model into reviewable schematics, CAD files and engineering schedules. Create and revise the model from an MCP client or the command line, trace physical connections and verify the files against the exact revision that produced them.

[**Türkçe**](README.tr.md) · [Quick start](#quick-start) · [Connect MCP](#connect-an-mcp-client) · [Preview status](#preview-status) · [Brief for the launch team](docs/project-brief.md)

> **Türkçe başlangıç rehberi** · [Windows’a kurun](docs/kurulum.tr.md) · [Kurulum mesajı ve 12 hazır prompt](docs/promptlar.tr.md) · [Cep rehberi (PDF)](docs/media/panodraw-baslangic-tr.pdf)

<p align="center">
  <a href="docs/media/showcase/README.md"><img src="docs/media/showcase/01-motor.png" width="480" alt="Panodraw MCP · Vakum pompası güç devresi"></a>
</p>

> **Engineering preview** · Python 3.12 · Windows and Linux · MCP stdio and CLI · Apache-2.0

## What you can do

| Workflow | What Panodraw exposes |
| --- | --- |
| Author a project | Build a versioned model of devices, physical ports, nets, conductors, cables, cores, terminals and I/O. Attach source references and keep unanswered engineering questions visible. |
| Revise with confidence | Submit batches against the expected model hash. Rename equipment and continue working from a new client session while retaining physical identities and existing valid wire numbers. |
| Draw and document | Export TECHNICAL PDF and DXF packages plus CSV and JSON schedules for materials, conductors, cables, cores, terminals, I/O and supported network links. |
| Extend the symbols | Load a versioned, data-only catalog in a v2 project. Bind symbols to real ports and paths. PDF and DXF share the geometry. DXF exports use native inserts, polylines, circles and arcs. |
| Check actual deliverables | Read back written files, verify the archived model and manifest, and keep visual and electrical review findings tied to the candidate revision. |

The initial focus is machine and automation panels. Included examples cover motor feeders, field inputs, VFD and servo branches, Ethernet, EtherCAT, RS-485 and motor feedback.

## Quick start

Install Python 3.12 and [uv](https://docs.astral.sh/uv/getting-started/installation/).

~~~sh
git clone https://github.com/ufukefekaya-tr/panodraw-mcp.git
cd panodraw-mcp
uv sync --locked --python 3.12
uv run --locked panodraw --help
uv run --locked python examples/automation_demo.py ./workspace
~~~

The automation demo creates a synthetic two-enclosure project. The preview run produced nine sheets, 36 conductors and four connector-level links. Its artifacts land in `workspace/projects/automation-review/builds/review`. Start with a fresh workspace to repeat the demo from its first revision. For a smaller project, run [the motor-feeder demo](examples/demo.py) with the same command pattern.

~~~text
workspace/projects/automation-review/builds/review/
├── TECHNICAL/         PDF and per-sheet DXF
├── lists/             Terminal plan, printable schedules, CSV and JSON
├── fonts/             Fonts and notices for the drawing package
├── model.json         Exact model snapshot
└── manifest.json      Revision, engine and artifact hashes
~~~

### Trace a terminal from cabinet to field

[Open the 36-page sample project](docs/media/vacuum.pdf) · [Motor control](docs/direct-start.md) · [Automation](docs/automation.md) · [Parts](docs/parts.md) · [Revision reports](docs/report-changes.md)

| Contactor | Coil | Valve | Terminal |
| --- | --- | --- | --- |
| [![KM1 ana kontakları](docs/media/showcase/02-kontaktor.png)](docs/media/showcase/sheet-0003.dxf) | [![KM1 bobini](docs/media/showcase/03-bobin.png)](docs/media/showcase/sheet-0009.dxf) | [![Valf kumandası](docs/media/showcase/04-valf.png)](docs/media/showcase/sheet-0010.dxf) | [![Klemens planı](docs/media/showcase/05-klemens.png)](docs/media/showcase/terminal-plan-0001.dxf) |

[Turkish visual kit](docs/media/showcase/README.md) · [Full sheet](docs/media/motor-power.png) · [Symbol catalog](docs/media/symbol-catalog.pdf)

This synthetic project has 14 circuit sheets and 50 terminals. Its file checks pass. Port capacity, power data and manufacturer evidence remain open. Use the sample to explore navigation and drawing output.

Build the [two-cabinet vacuum forming example](examples/vacuum/brief.txt) in a fresh workspace.

~~~sh
uv run --locked python examples/vacuum/run.py ./machine-workspace
~~~

Start with `machine-workspace/projects/tf-vac-01/builds/technical-01/project.pdf`. Select **X1:1** on circuit sheet 3. A PDF reader with internal link support takes you to the terminal row on page 15. Check the cabinet and field destinations, both wire numbers and the cable core. Select the terminal tag or sheet number in the row to return to the circuit.

The MCP and CLI `drawing` build response includes the full path in `project_pdf`. A project without defined terminals has no terminal plan. Unused positions do not link to unrelated circuits.

The printed cable schedule shows each core and its endpoints. Unassigned cores stay distinct from documented spares. For local expansion modules you can declare the module order and read it back with `reports` and `name=module_bus`. See [validation and data entry](docs/validation.md).

Separate files are also available. On sheet 3 of `TECHNICAL/drawing.pdf`, follow wire 36 from FR1:T1 to X1:1. Wire 37 continues through core 1 of W03 to M1:U. The first row of `lists/terminal-plan.pdf` traces both sides of the same terminal. Each terminal sheet also has a DXF. See `lists/schedules.pdf` for I/O, network connections, materials, wires and open inputs. Schedule pages are counted separately from schematics.

In MCP or the CLI, check `terminal_plan` in the `drawing` response for strip and terminal counts, open sides and paths. Use `reports` with `name=terminals` to read the connections. If no terminals are defined, the PDF path is null. Missing hardware is never inferred. This synthetic example lacks manufacturer evidence, so `ENGINEERING_EVIDENCE` remains open.

To investigate a terminal warning, use `project(operation="evidence", section="terminal_conflicts", project_id="…")`. [Compare current and archived labels](docs/validation.md#terminal-legends-and-archived-labels).

<details>
<summary>See a full field-input sheet</summary>

[![A rendered Panodraw technical sheet with a synthetic 12 V field input circuit.](docs/media/field-input.png)](docs/media/field-input.pdf)

The field-input example is a real review-draft export. Open the [PDF](docs/media/field-input.pdf) or the [DXF](docs/media/field-input.dxf) to inspect the wiring, terminals and voltage labels.

</details>

## Connect an MCP client

Register the local stdio server with absolute checkout and data paths. The data directory is the project's durable workspace.

~~~json
{
  "mcpServers": {
    "panodraw": {
      "command": "uv",
      "args": [
        "run", "--locked", "--directory", "/absolute/panodraw-mcp",
        "panodraw-mcp", "--workspace", "/absolute/projects"
      ]
    }
  }
}
~~~

Codex can register the same command from the terminal.

~~~sh
codex mcp add panodraw -- uv run --locked --directory "/absolute/panodraw-mcp" panodraw-mcp --workspace "/absolute/projects"
~~~

Use your platform's absolute path syntax. The core runs locally. The MCP host applies its own data policy to tool responses. See the [Codex MCP setup guide](https://developers.openai.com/codex/mcp).

## Workflow

~~~mermaid
flowchart LR
    A["MCP client or CLI"] --> B["Versioned electrical model"]
    B --> C["Connectivity and validation"]
    C --> D["TECHNICAL PDF, DXF and lists"]
    D --> E["Artifact readback"]
    E --> F["Independent draft review"]
    F -->|Open finding| B
~~~

1. Open `project` with `operation: "schema"` or use `catalog` to inspect the data contract. Create a v2 project to use symbol selections and source reconciliation.
2. Submit one revision-checked `design` batch. Record the source for device roles, manufacturer pins and inputs. Keep unknown hardware data open.
3. Trace the result with `connectivity`. Run `validate` and `numbering`. Fill missing physical conductor numbers while preserving existing valid numbers.
4. Build with `drawing`, use a fresh `build_id` and the current hash, then call `verify` to read the actual files and their manifest.
5. Use `review` for the exact candidate. After a RED finding, revise, regenerate and request independent retests. Review acceptance requires a configured external attestation authority.

The CLI consumes the same JSON as the MCP tools through `--input`, `--stdin` or `--json`.

<details>
<summary>All 13 tools</summary>

| Tool | Purpose |
| --- | --- |
| `project` | Create, list, inspect or migrate a project. Inspect schemas and [source evidence](docs/migration.md#local-evidence). |
| `requirements` | Inspect recorded decisions and outstanding technical inputs. |
| `catalog` | Find templates, symbol libraries and read their geometry. |
| `design` | Apply source-bound commands as a revision-checked batch. |
| `connectivity` | Inspect model connections or trace between endpoints. |
| `calculate` | Estimate motor input current using explicit assumptions. |
| `numbering` | Assign identifiers to conductors and selected equipment. |
| `validate` | Run scoped model and document checks. |
| `drawing` | Plan sheets or build an archived TECHNICAL package. |
| `reports` | Read schedules with pagination. |
| `revision` | Inspect history, compare revisions or restore as a new revision. |
| `review` | Record review goals, candidate artifacts, findings and retests. |
| `verify` | Read the archived PDF, DXF and schedules against the revision. |

</details>

## Preview status

- **0.1.0a13 verification.** The Windows test suite passed 391 tests. Across five generated cases, independent checks matched 36 schematic sheets to their function names, DXF title blocks and PDF bookmarks. One case deliberately stresses the title length limit.
- **Drawing scope.** Supported circuits use vertical multi-line power paths, ladder control and compact title blocks. Other circuits use the general wiring view. Check routing, references and print legibility on new panel configurations.
- **Engineering scope.** Output packages carry review-draft status. Model checks and artifact readback have separate results. Formal IEC conformity, hardware qualification, protection selection and construction approval remain separate engineering decisions.

| Documentation | Read it for |
| --- | --- |
| [Technical symbols](docs/technical-symbols.md) | Catalog format, source-bound selections, pins and native CAD entities |
| [Project migration](docs/migration.md) | Versioned models, isolated migration destinations and reconciliation |
| [Validation coverage](docs/validation.md) | Executable checks, status codes and scope limits |
| [Review loop](docs/review.md) | Candidate hashes, external attestation, RED findings and retests |
| [Engine experiments](docs/engine-comparison.md) | The comparative research behind the drawing work |
| [Project and launch brief](docs/project-brief.md) | Positioning, reproducible examples and which claims the preview supports |

For development, run `uv run --locked ruff check .`, `uv run --locked pytest -q` and `uv build --wheel`. The [CI workflow](.github/workflows/ci.yml) exercises Windows and Ubuntu.

Source code uses the [Apache-2.0 license](LICENSE). See [third-party notices](THIRD_PARTY_NOTICES.md) for fonts and runtime components.
