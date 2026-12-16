# Technical symbols

The installed catalog is `panodraw.symbols/v1`. Its release, author, declared license, geometry and physical attachment points are data. `catalog` lists families, device/path compatibility and pin roles. Pass `include_geometry: true` to read the actual vector definitions. A project ID adds the project's own catalog to the result without accessing its reference URLs.

The built-in vectors are original schematic artwork. The source list below describes the engineering functions represented. The project uses the IEC database as a reference. Formal IEC 60617 conformance remains unassessed. Product-specific pin values, coil suppression, the state of an unidentified contact and safety functions require separate project evidence.

## Project selection

In a version 2 project, submit a revision-checked `design` command with `op: "symbols"`. Its `value.bindings` connects a catalog entry to a real device or real device path. A binding includes a project source and the electrical object ID. Path bindings map anchors `a` and `b` to that path's ordered endpoints. Device bindings map each declared pin to the device's own port. Diagram layout must place all mapped pins at the actual attachment points. A composed diagram that cannot fit the selected device fails with a layout diagnostic.

```json
{
  "op": "symbols",
  "value": {
    "bindings": [
      {
        "target": "path",
        "id": "incoming-disconnect-l1",
        "symbol": "rotary-disconnector",
        "source": "disconnect-selection",
        "ports": {"a": "disconnect-in-l1", "b": "disconnect-out-l1"}
      }
    ]
  }
}
```

An external library can be supplied as an inline object in `value.external` on the same command. Send its canonical SHA-256 in `external_sha256`. The digest is the lowercase hex SHA-256 of the schema-validated JSON data, serialized with sorted keys, ASCII escapes and comma and colon separators without whitespace. This representation includes declared defaults. The parsed model and its data travel together with the revision. The license field accepts SPDX expressions, including `LicenseRef-*` for local license identifiers. The reference field is descriptive text. Redistribution needs separate evidence.

Device-path geometry retains its nominal body across different path lengths. Extension leads reach the exact physical endpoints. A multi-pole group in a drive drawing gets one shared actuator when every pole has the same selected actuator. The catalog also has assembly examples for recognition and documentation. Their graphics carry no circuit endpoints and are distinct from the per-pole symbols used in active circuit paths.

Published sheet outputs use the same planned shapes in both PDF and DXF. DXF symbol blocks can contain LINE, ARC, CIRCLE and closed LWPOLYLINE geometry. Verification reads INSERT transforms, native primitives and plot attributes as well as the copper conductor layers. Migrated source claims for unwired terminals can appear as open stubs on the device body. They add no conductor, interlock or new model port.

## Reference material

- Schematic symbol families and terminology. [IEC 60617 Database](https://webstore.iec.ch/en/publication/2723)
- Switch-disconnector and automatic circuit breaker roles. [Schneider Electric ComPact NS](https://download.se.com/files?p_Doc_Ref=LVPED211021EN)
- Contactor main circuit and coil function. [Schneider Electric contactor guide](https://download.se.com/files?p_File_Name=CPTG011_EN+%28web%29.pdf#page=2)
- Three-pole thermal magnetic function. [Siemens SIRIUS 3RV2](https://cache.industry.siemens.com/dl/files/175/38695175/att_62258/v1/461258010000_RS-AD_007_201410240923355578.pdf#page=13)
- Servo power and encoder function. [Omron servo overview](https://www.ia.omron.com/support/guide/14/introduction.html)
- Active sensor face and output function. [Festo proximity sensors](https://www.festo.com/ie/en/c/products/sensors/inductive-proximity-switches-id_pim129)
- Fluid-power diagram convention and valve function. [ISO 1219-1](https://www.iso.org/standard/60184.html) · [Festo solenoid valves](https://www.festo.com/media/pim/896/D15000100121896.pdf#page=43)
