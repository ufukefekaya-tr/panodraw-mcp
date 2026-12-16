# Panodraw MCP

Panodraw MCP creates local electrical schematic review drafts from source-bound project data. An MCP client can create and revise a project, trace connections and produce PDF, DXF and schedules. The CLI uses the same service. The project targets Python 3.12 on Windows and Linux.

## Run from checkout

```shell
uv sync --locked
uv run panodraw --help
uv run python examples/demo.py workspace
uv run python examples/automation_demo.py workspace
```

The first demo creates a synthetic motor feeder and a PLC field input. The automation demo creates a VFD and servo, Ethernet, EtherCAT, linear RS-485 and motor feedback. Each uses a fresh project ID and writes a verified draft under `workspace/projects/<project-id>/builds/review`.

For MCP clients with a local stdio configuration, register `uv` with an absolute checkout and data directory.

```json
{
  "mcpServers": {
    "panodraw": {
      "command": "uv",
      "args": ["run", "--locked", "--directory", "/absolute/checkout", "panodraw-mcp", "--workspace", "/absolute/project-data"]
    }
  }
}
```

For an installed wheel, register the installed `panodraw-mcp` command with `--workspace`. Use the platform's absolute path syntax. `PANODRAW_WORKSPACE` supplies the default. Otherwise the data directory defaults to `Panodraw` under the user's home. The server can be started from an unrelated working directory.

## Author and revise

1. Call `project` with `operation: "schema"` or `catalog` to inspect the accepted inputs. Create a project and record sources and open requirements.
2. Use `design` with the current `expected_sha256` to apply one batch. The `upsert`, `remove`, `profile`, `motor_feeder` and `field_link` commands support explicit connections and the automation templates `drive_branch`, `cable_link` and `rs485_bus`. The templates use explicit source-bound interfaces. See the [motor example](examples/demo.py) and [automation example](examples/automation_demo.py).
3. Use `connectivity` and `validate`. Ask for missing part evidence, ratings, PLC addresses and pins. Call `numbering` to fill missing numeric wire numbers. Device, cable and terminal renumbering needs explicit selection. Existing wire numbers stay fixed.
4. Use `drawing` with `operation: "build"`, a fresh `build_id` and the current model hash. Use `verify` to read the exported package back. The PDF has internal links. `W` marks the same port, `T` a terminal continuation and `F` a device function relation. CSV and JSON schedules cover materials, wires, cables and cores, terminals and I/O.
5. Use `review` to track a draft goal and its exact manifests. After a RED, revise the design and request independent retests on the new files. Automated draft acceptance requires electrical and visual reviews attested by a trusted external launcher. Without it, review stays pending. See the [review loop and trust requirements](docs/review.md).
6. Use `revision` for history, differences and restoration as a new revision. The project and its evidence references survive client restarts. CLI tool arguments are the same JSON accepted by MCP. Supply them with `--input`, `--stdin` or `--json`.

Project data lives in `projects/<project_id>/project.json` under the configured workspace. History and builds are bound to the model hash. The manifest records renderer, source and font identities. Verify older builds with their original release. Store, back up and share the data directory under your organisation's rules. An MCP client receives tool responses within its own data policy.

Select `project_version: "v2"` on creation for source questions, capacity declarations and proposed interfaces. Existing callers default to v1. The [migration guide](docs/migration.md) covers a separate v2 destination and source reconciliation.

## Scope of this alpha

PDF and DXF cover a functional schematic with explicit series devices, conductors, feedthrough terminals and port references. The `diagrams` model table supports composed three-phase drive and transformer heating sheets using existing device, terminal and conductor identities. The sole drawing profile is TECHNICAL. Review older dual-profile builds with the version that generated them. Circuits without a composition use the general wiring view. Every exported package remains a review draft. The drive templates cover three-phase VFD and servo functional circuits. The network templates distinguish connector cables from conductive RS-485 wires. Cable selection, signal mapping, protection and commissioning require project evidence.

The optional IEC profile adds documented PE paths, printed reference identity and document checks. Run `validate` with `scope: "iec"` and an optional verified `build_id`. Hardware qualification, physical enclosure layout and manufacturing release require separate engineering evidence. The review package carries a draft notice. See [coverage](docs/validation.md) and [candidate experiments](docs/engine-comparison.md).

```shell
uv run ruff check .
uv run pytest
uv build --wheel
```

Source code is licensed under [Apache-2.0](LICENSE). Runtime dependencies retain their own licenses.
