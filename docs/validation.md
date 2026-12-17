# Validation coverage

## Functional sheet titles

The page planner names each functional sheet from its assigned circuits in
reading order. Repeated titles get a part number, such as `(2/3)`. The MCP
plan and PDF bookmarks retain the full title. The PDF and DXF title blocks
use one or two lines at the same 2.5 mm cap height. When the full list
exceeds two lines, `(+N)` counts the omitted middle names and `...` marks
shortened text. An unbreakable oversized field can still fail the build.
Readback checks the title cell separately from the circuit labels and
checks the PDF bookmark text and target. These checks do not assess
engineering terminology or certify page legibility.

## Terminal legends and archived labels

Use `project` with `operation="evidence"`, `section="terminal_conflicts"` and the project ID to read findings. The same diagnostics run in `validate` for `electrical`, `drawing`, `all` and `release`. Each conflict blocks signed acceptance. A draft stays readable for correction. `verify` checks file integrity separately.

| Rule | What is compared |
|---|---|
| `TERMINAL_LABEL_CONSISTENCY` | Each current inner and outer port caption against its declared electrical role. Recognized whole labels include L, L1–L3, N, PE, signed DC voltages and voltages with explicit AC/DC markers. |
| `ARCHIVE_TERMINAL_LABEL_CONSISTENCY` | Available mapped and alias fields in the hash-bound import against the original strip, position, side and role. Later renaming a strip leaves this comparison unchanged. |

The first count covers terminal sides. The second covers individual field comparisons. An absent comparison set returns `NOT_APPLICABLE`. An unmarked voltage, free text, a signal name or a manufacturer's pin number does not establish a role. A pass only covers these explicit contradictions. It cannot validate ratings, installation or safe operation.

Findings identify the enclosure, strip, position, side, port, observed value and affected wire IDs. `proposed_wires` is separate from `wires`. Archive findings include the exact source pointer and record digest. Use the pagination controls `offset` and `limit`. A corrected design can still have an unresolved source conflict.

## Rule results

The rule result distinguishes `PASS`, `FAIL`, `NOT_RUN` and `NOT_APPLICABLE`. The CLI returns a nonzero code for a failed or unrun requested check.

| Scope | Executable checks |
|---|---|
| Project validation | Typed identities, referenced objects, distinct physical wire numbers, terminal direction, net continuity and device functions |
| Network templates | Connector compatibility, directed EtherCAT port pairing, separate D1/D0/common lanes, linear serial segments and cable ownership |
| Verified drawings | Conductors and connector links read from distinct DXF layers, visible labels and symbols, PDF links, physical page dimensions, and parity with the model and schedules |
| IEC design and document review | Rules below, with explicit status and evidence basis |
| Physical panel layout, safety and release | NOT_RUN |

The combined `project.pdf` keeps the technical sheet numbers and appends terminal plans and schedules. For automatically composed multi-line drawings, `verify.profiles.TECHNICAL.plot_audit.terminal_round_trips` counts actual DXF symbol positions linked to their PDF strip, position and enclosure with a working return to the original symbol. The count excludes unused positions. Separate drawing and schedule PDFs keep their own page sequences. The audit also compares cable tags, core labels, potentials and wire numbers on each side in the CSV and JSON exports.

Use `validate` with scope `all`, `drawing` or `iec` and a `build_id` to include the current revision's TECHNICAL package. The result identifies the verified manifest. A stale build is rejected. Without a build, artifact checks stay `NOT_RUN`. The `all` result includes the IEC review rules and independent qualification limits. A package can pass readback while engineering evidence is incomplete.

### Electrical declarations

Historical v1 records remain readable. New revisions, restores, numbering and drawing requests reject conflicting declarations. Use `validate` with scope `electrical` for rule codes and affected object IDs.

- Synthetic sources can describe a fixture. Physical pins and part models require a manufacturer source with a document reference and SHA-256. A brand alone can be a user decision. Manufacturer declarations remain `DECLARED_UNVERIFIED` until independently checked. A digest supplied by the author identifies a claimed document.
- A PLC address requires a user decision or manufacturer source. Visible ASCII addresses are compared case-insensitively within each controller. Leave unknown addresses, pins and models unset. Placeholder text such as `TBD` is rejected.
- A shared feeder may traverse multiple feedthroughs before branching at a physical terminal. The drawing shows each terminal once and links continuations by actual port. The plotted audit checks the physical connection and both directions of each sheet link. The feeder needs an unambiguous path to a source and a local outgoing wire in that function. Nested forks and unsupported loops can still stop planning. Wiring capacity is a separate engineering check. Omit `capacities` without manufacturer evidence and keep any open capacity findings.
- Ordinary conductors must have unique unordered endpoint pairs. Wire numbers retain their printed form. For comparison and allocation `01` reserves `1`.
- The printable cable schedule includes unused cores. Set `spare: true` only with an explicit source for that designation. A reserved core cannot carry a conductor. Unassigned cores without this declaration remain unassigned.
- To document local module order, supply `module_buses` in the complete `design` command with `op="declarations"`. Preserve the other declarations when replacing this value. Each bus needs an ID, interface, ordered device IDs in the same enclosure and an existing source ID. For example, `{"id":"bus1","interface":"Local","devices":["plc","di","do"],"source":"layout"}` requires those devices and evidence in the project. Read back the declared order with `reports` and `name="module_bus"`. Internal bus order adds no cable connections.
- Ports and potentials must agree on role. Optional `voltage_v` values express nominal magnitudes using the same reference for a connected circuit. Optional `current_type` values are `ac` and `dc`. A line potential may declare a case-insensitive ASCII `phase` key. Conflicting declarations on a net or across a switching contact are rejected. Unknown phase relationships remain unassessed. Free-text labels provide no numerical ratings.
- Mark an explicit source PE port on a supply or boundary with `pe_origin: true`. The model trace uses only PE conductors and PE feedthroughs. Other supply PE ports remain destinations. Missing origins or destinations leave the check unassessed.
- An active AC motor needs wired line ports. A declared `phase_count` constrains their count. Repeated phase identities and inconsistent known voltages fail. Missing phase data remains unassessed. A DC motor needs wired `positive` and `return` ports with no AC phase count. Mixed feeds on one motor are unsupported. Set `service_state` to `unused` for disconnected equipment.
- The current estimator returns a mathematical estimate and an optional comparison to a caller-declared `equipment_range`. An absent range leaves the comparison unassessed. An out-of-range input fails that comparison. Engineering qualification and protection selection stay `NOT_RUN` even inside the range.

### IEC review coverage

| Publication and clause | Implemented check | Remaining evidence |
|---|---|---|
| [IEC 61082-1:2014](https://webstore.iec.ch/en/publication/4469) 4.4, 5.1, 5.4, 5.6, 5.7 | Model-bound document and page ID, paper frame, measured lettering and label fit on exported pages | Full document presentation review |
| IEC 61082-1 5.8, 5.9 | Multi-line drawings with coupling data also use an independent check of printed zones against PDF destinations and return links by type and page pair | Engineering meaning of each grouped reference and full visual review |
| IEC 61082-1 5.12 | NOT_RUN | Normative symbol selection and presentation against [IEC 60617](https://webstore.iec.ch/en/publication/2723) |
| [IEC 81346-1:2022](https://webstore.iec.ch/en/publication/64021) 5, 6 | Normalized printed identity uniqueness within the same declared location, including terminal designation | Full project aspect and classification structure |
| [IEC 60204-1:2016+AMD1:2021](https://webstore.iec.ch/en/publication/71256) 8.2, 18 | Model paths from declared PE ports to explicit PE origins. Multi-line projects also trace the plotted path through checked geometry and feedthroughs | Equipment applicability, sizing, installation and measured continuity |

### Reading the result

`verify.status` checks archived file integrity. Inspect `verify.checks` to distinguish plotted connectivity, PE reachability and independent review. In coupled projects, `profiles.TECHNICAL.plot_audit` reports actual conductor and link endpoints, terminals, PDF links and table counts. The second reader takes its expectations from the archived model without invoking the layout compiler. Manually composed and legacy drawings retain their existing readback and return `NOT_RUN` for this additional check.

Use `validate` with `scope=iec` and the matching build ID. When a path cannot be traced, `PROTECTIVE_BONDING_MODEL_PATH.open_paths` identifies each group of ports, wires and terminals. The printable schedule identifies affected endpoints and sheets. In a linked drawing, a warning in the title block opens the first affected group on that sheet. Each flagged terminal row links to its own group. Select the report status to return to the affected terminal when available. These warnings describe missing evidence in the model. Physical continuity requires measurement. A shared label or two ports on one drive provides no evidence of an internal bond. Missing origins leave the check unassessed. An isolated branch alongside a declared source fails. Physical continuity remains untested.

The composed control and field drawings use original functional glyphs. [IEC drawing guidance](https://www.iec.ch/standards-development/graphics-figures#diagrams) points to the [IEC 60617 symbol database](https://webstore.iec.ch/en/publication/2723) and IEC 61082-1. A licensed symbol-by-symbol conformity review remains outstanding.

The IEC profile uses the same precedence for `status` and `evaluated_status`. Any failed rule yields `FAIL`. Otherwise, an unassessed rule yields `NOT_RUN`. Only a fully evaluated set with passing checks can yield `PASS`. A set containing only inapplicable rules yields `NOT_APPLICABLE`. `conformity` remains `NOT_ASSESSED`. Publication references identify review topics.

## One-sided terminal positions

An automatic multi-line sheet can show a terminal with only its inner or only its outer port wired. The other side is labelled `OPEN` or `AÇIK` at the symbol and in the terminal plan. The compiler checks the entire model before treating a side as unused. A wire in another function cannot silently disappear behind this label. Incomplete device paths still stop planning.

The plotted check requires the visible mark on the open side of the terminal, the real wire end attached on the other side, the matching schedule row and both directions of the PDF link. This check does not establish spare capacity or a field connection. A fully unwired terminal remains in the plan without a fabricated wire.

## Reading printed continuations

On automatic multi-line sheets, `W /3.A2 L2` points to sheet 3, zone A2. When several wires continue from one sheet to another, the final field identifies the port. If the local names repeat, the label includes the equipment tag or enclosure to distinguish the endpoints. The plot check rejects ambiguous W labels on the same sheet pair. PDF link coordinates and the printed zone are checked separately. A port name can be a functional label when no manufacturer pin is documented.
