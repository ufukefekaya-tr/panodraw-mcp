# Panodraw MCP

**Local ECAD automation for industrial control panels.**

Panodraw turns a versioned electrical model into reviewable schematics, CAD files and engineering schedules. Create and revise the model from an MCP client or the command line, trace physical connections and verify the files against the exact revision that produced them.

[**Türkçe**](README.tr.md) · [Quick start](#quick-start) · [Connect MCP](#connect-an-mcp-client) · [Preview status](#preview-status) · [Brief for the launch team](docs/project-brief.md)

[![Panodraw technical symbol catalogue. Twelve native symbols from the engineering preview.](docs/media/symbol-catalog.png)](docs/media/symbol-catalog.pdf)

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

Use Python 3.12, [uv](https://docs.astral.sh/uv/getting-started/installation/) and read access to this private repository.

~~~sh
git clone --branch codex/ecad-preview https://github.com/ufukefekaya-tr/panodraw-mcp.git
cd panodraw-mcp
uv sync --locked --python 3.12
uv run --locked panodraw --help
uv run --locked python examples/automation_demo.py ./workspace
~~~

The automation demo creates a synthetic two-enclosure project. The preview run produced nine sheets, 36 conductors and four connector-level links. Its artifacts land in `workspace/projects/automation-review/builds/review`. Start with a fresh workspace to repeat the demo from its first revision. For a smaller project, run [the motor-feeder demo](examples/demo.py) with the same command pattern.

~~~text
workspace/projects/automation-review/builds/review/
├── TECHNICAL/         PDF and per-sheet DXF
├── lists/             CSV and JSON engineering schedules
├── fonts/             Fonts and notices for the drawing package
├── model.json         Exact model snapshot
└── manifest.json      Revision, engine and artifact hashes
~~~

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
| `project` | Create, list, inspect or migrate a project. Read its schemas. |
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

- **Verified in this preview.** 145 automated tests passed on both Windows and WSL Linux. A fresh local installation on each platform exposed all 13 MCP tools, generated a review package and reopened the same project in a second session. An independent 400 dpi catalog review recognized 22 of 25 symbol families in the final trial.
- **Drawing work in progress.** Compact title blocks, vertical multi-line power paths, ladder control diagrams and efficient automatic placement across different panel variants are the visual target. Current compositions cover supported function families. Other circuits use the general wiring view.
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
