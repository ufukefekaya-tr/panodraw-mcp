# Automation circuits in a V2 project

Use `project(operation="schema")` for the command schema. Call `catalog(query="automation")` for template and configuration identifiers. Both stdio and the CLI accept `design` with the current `expected_sha256` and a list of commands.

Start with a `user_decision` source. Capture the machine brief with `request` and record confirmed answers with `answers`. Supply the brief's `intent_id` when compiling its circuits. The requested families must cover the addition. A structured study may also start directly from a source and typed inputs. Questions left open stay visible through `requirements`.

## Example

This example assumes a recorded functional decision named `study`. No product order code or real pin is asserted. The PLC uses a positive-switched DC output and a zero-volt input common. The valve rating, suppression and protection need separate engineering review.

```json
{
  "op": "automation",
  "request": {
    "version": "automation/v1",
    "id": "station",
    "source": "study",
    "controllers": [
      {
        "id": "cpu", "tag": "A1", "enclosure": "P1",
        "supply_tag": "DC1", "control_v": 24,
        "input_common": "DI-COM", "output_common": "DO-COM"
      }
    ],
    "circuits": [
      {
        "id": "push", "title": "Transfer valve",
        "field": "Machine", "field_tag": "YV1",
        "strip_tag": "X5", "cable_tag": "W5",
        "plc": "cpu", "direction": "DO", "kind": "valve",
        "channel_label": "OUT1",
        "signal": {"position": "1", "core": "1", "field_label": "+"},
        "reference": {"position": "2", "core": "2", "field_label": "-"}
      }
    ]
  }
}
```

The missing address creates `push-address`. When a source assigns a logical address, supply both `address` and `address_source` on the circuit. Keep them separate from the electrical port label. Project-local generic mappings require an explicit user decision. For subsequent additions use new group and member IDs and reference the existing PLC by ID. Number wires again after the addition. Assigned conductors retain their numbers. A group is an additive declaration. Revert to an earlier revision and resubmit corrected declarations for structural changes. The compiler guards against partial edits to generated connections.

## Covered topologies

| Input | Meaning and limits |
| --- | --- |
| `controllers` | DC boundary, supply pair, input common at return, output common at positive. A local expansion bus shares an address space. |
| `circuits` | One cable and strip per circuit. DI uses a three-wire sensor. DO supports a valve coil or load. AI and AO require an explicit analog common and separate signal and reference conductors. Externally powered instruments need a separate supply design. |
| `axes` | Three-phase AC supply, declared protection, drive, motor and PE. Declare the ordered three phases, inlet and outlet labels, motor labels, terminal positions and cores. Servo requires a sourced feedback assembly. Drive ratings and command interfaces remain open. |
| `links` | Ethernet or EtherCAT between explicitly declared nodes, drives or unprofiled controllers. Each connector has a label, an interface and a source. EtherCAT goes from OUT to IN. Encoder routing goes from the declared drive connector to its own motor. |

All field cores use panel-to-field A/B order, including sensor returns. Link A/B denotes connector order. The functional circuit does not certify that a product supports the requested protocol. Terminal strips, wired returns and cable assemblies are model records. A cable link has no invented core or conductor number.

## Optional documented PLC configuration

Select `click_02dr_voltage_example` explicitly on a controller, with `input_common` set to `C1`, `output_common` to `C2` and the supply to 24 V DC.

```json
{"profile":"click_02dr_voltage_example","terminals":"ch2","addresses":"ch3"}
```

Register both manufacturer source IDs with their exact document hashes and place the matching original files in the workspace's `evidence/<sha256>` store. The hashes are returned by the catalog. The package contains no manufacturer PDFs. The [CLICK manual, chapter 2, pp. 58–60](https://cdn.automationdirect.com/static/manuals/c0userm/ch2.pdf#page=58) identifies the C0-02DR-D terminals. The [CPU example, chapter 3, pp. 42 and 44](https://cdn.automationdirect.com/static/manuals/c0userm/ch3.pdf#page=42) shows a selectable voltage configuration. Confirm the actual software configuration for each machine.

| Direction | Pin | Address in this example | Common |
| --- | --- | --- | --- |
| DI | X1–X4 | X001–X004 | C1 |
| DO | Y1–Y4 | Y001–Y004 | C2 |
| AI | AD1V, AD2V | DF1, DF2 | ACOM |
| AO | DA1V, DA2V | DF3, DF4 | ACOM |

Use `address_source` equal to the registered chapter 3 ID. Current-mode pins and alternative register maps are outside this configuration. Missing or changed evidence blocks committing or building dependent automation. Inspect `requirements.automation_documents`, `validate` and `verify` separately. File verification alone provides no electrical or manufacturing approval.
