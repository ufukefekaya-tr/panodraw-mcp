# Panodraw MCP

Panodraw MCP creates local electrical schematic review drafts from source-bound project data. An MCP client can create and revise a project, trace connections and produce PDF, DXF and schedules. The CLI uses the same service. Python 3.12 is tested on Windows.

## Run from checkout

```shell
uv sync --locked
uv run panodraw --help
uv run python examples/demo.py workspace
```

The demo creates a synthetic three-phase motor feeder and a PLC field input. The chosen workspace must have no existing `demo-panel` project. The verified draft is under `workspace/projects/demo-panel/builds/review`.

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
2. Use `design` with the current `expected_sha256` to apply one batch. The `upsert`, `remove`, `profile`, `motor_feeder` and `field_link` commands support explicit connections and two generic starters. The motor starter uses caller-selected phase and PE connections. The field link uses caller-selected PLC and field ports. See [the example](examples/demo.py).
3. Use `connectivity` and `validate`. Ask for missing part evidence, ratings, PLC addresses and pins. Call `numbering` to fill missing numeric wire numbers. Device, cable and terminal renumbering needs explicit selection. Existing wire numbers stay fixed.
4. Use `drawing` with `operation: "build"`, a fresh `build_id` and the current model hash. Use `verify` to read the exported package back. The PDF has internal links. `W` marks the same port, `T` a terminal continuation and `F` a device function relation. CSV and JSON schedules cover materials, wires, cables and cores, terminals and I/O.
5. Use `revision` for history, differences and restoration as a new revision. The project and its evidence references survive client restarts. CLI tool arguments are the same JSON accepted by MCP. Supply them with `--input`, `--stdin` or `--json`.

Project data lives in `projects/<project_id>/project.json` under the configured workspace. History and builds are bound to the model hash. The manifest records renderer, source and font identities. Verify older builds with their original release. Store, back up and share the data directory under your organisation's rules. An MCP client receives tool responses within its own data policy.

## Scope of this alpha

PDF and DXF cover a functional schematic with explicit series devices, conductors, feedthrough terminals and port references. The generic symbols and automatic layout require further industrial review. Other device families can be represented with explicit ports and wires. DEVICE templates for drives, industrial buses, protection coordination and specialist circuits are future work.

Current checks cover model references, net continuity, field terminal paths and output readback. Safety qualification, standards conformity, layout of physical enclosures and manufacturing release are unqualified. The review package carries a draft notice. See [coverage](docs/validation.md) and [candidate experiments](docs/engine-comparison.md).

```shell
uv run ruff check .
uv run pytest
uv build --wheel
```

Source code is licensed under [Apache-2.0](LICENSE). Runtime dependencies retain their own licenses.
