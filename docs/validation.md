# Validation coverage

The rule result distinguishes `PASS`, `FAIL`, `NOT_RUN` and `NOT_APPLICABLE`. The CLI returns a nonzero code for a failed or unrun requested check.

| Scope | Executable checks |
|---|---|
| Project validation | Typed identities, referenced objects, distinct physical wire numbers, terminal direction, net continuity and device functions |
| Network templates | Connector compatibility, directed EtherCAT port pairing, separate D1/D0/common lanes, linear serial segments and cable ownership |
| Verified drawings | Conductors and connector links read from distinct DXF layers, visible labels and symbols, PDF links, physical page dimensions, and parity with the model and schedules |
| IEC design and document review | Rules below, with explicit status and evidence basis |
| Physical panel layout, safety and release | NOT_RUN |

Use `validate` with scope `all`, `drawing` or `iec` and a `build_id` to include the current revision's TECHNICAL package. The result identifies the verified manifest. A stale build is rejected. Without a build, artifact checks stay `NOT_RUN`. The `all` result includes the IEC review rules and independent qualification limits. A package can pass readback while engineering evidence is incomplete.

### Electrical declarations

Historical v1 records remain readable. New revisions, restores, numbering and drawing requests reject conflicting declarations. Use `validate` with scope `electrical` for rule codes and affected object IDs.

- Synthetic sources can describe a fixture. Physical pins and part models require a manufacturer source with a document reference and SHA-256. A brand alone can be a user decision. Manufacturer declarations remain `DECLARED_UNVERIFIED` until independently checked. A digest supplied by the author identifies a claimed document.
- A PLC address requires a user decision or manufacturer source. Visible ASCII addresses are compared case-insensitively within each controller. Leave unknown addresses, pins and models unset. Placeholder text such as `TBD` is rejected.
- Ordinary conductors must have unique unordered endpoint pairs. Wire numbers retain their printed form. For comparison and allocation `01` reserves `1`.
- Ports and potentials must agree on role. Optional `voltage_v` values express nominal magnitudes using the same reference for a connected circuit. Optional `current_type` values are `ac` and `dc`. A line potential may declare a case-insensitive ASCII `phase` key. Conflicting declarations on a net or across a switching contact are rejected. Unknown phase relationships remain unassessed. Free-text labels provide no numerical ratings.
- Mark an explicit source PE port on a supply or boundary with `pe_origin: true`. The model trace uses only PE conductors and PE feedthroughs. Other supply PE ports remain destinations. Missing origins or destinations leave the check unassessed.
- An active AC motor needs wired line ports. A declared `phase_count` constrains their count. Repeated phase identities and inconsistent known voltages fail. Missing phase data remains unassessed. A DC motor needs wired `positive` and `return` ports with no AC phase count. Mixed feeds on one motor are unsupported. Set `service_state` to `unused` for disconnected equipment.
- The current estimator returns a mathematical estimate and an optional comparison to a caller-declared `equipment_range`. An absent range leaves the comparison unassessed. An out-of-range input fails that comparison. Engineering qualification and protection selection stay `NOT_RUN` even inside the range.

### IEC review coverage

| Publication and clause | Implemented check | Remaining evidence |
|---|---|---|
| [IEC 61082-1:2014](https://webstore.iec.ch/en/publication/4469) 4.4, 5.1, 5.4, 5.6, 5.7 | Model-bound document and page ID, paper frame, measured lettering and label fit on exported pages | Full document presentation review |
| IEC 61082-1 5.8, 5.9 | PDF link destinations compared to the planned pages and coordinates | Independent reconstruction of reciprocal page-zone references |
| IEC 61082-1 5.12 | NOT_RUN | Normative symbol selection and presentation against [IEC 60617](https://webstore.iec.ch/en/publication/2723) |
| [IEC 81346-1:2022](https://webstore.iec.ch/en/publication/64021) 5, 6 | Normalized printed identity uniqueness within the same declared location, including terminal designation | Full project aspect and classification structure |
| [IEC 60204-1:2016+AMD1:2021](https://webstore.iec.ch/en/publication/71256) 8.2, 18 | Model paths from declared PE ports to explicit PE origins | Independent plotted trace, equipment applicability, sizing, installation and measured continuity |

The composed control and field drawings use original functional glyphs. [IEC drawing guidance](https://www.iec.ch/standards-development/graphics-figures#diagrams) points to the [IEC 60617 symbol database](https://webstore.iec.ch/en/publication/2723) and IEC 61082-1. A licensed symbol-by-symbol conformity review remains outstanding.

The IEC profile uses the same precedence for `status` and `evaluated_status`. Any failed rule yields `FAIL`. Otherwise, an unassessed rule yields `NOT_RUN`. Only a fully evaluated set with passing checks can yield `PASS`. A set containing only inapplicable rules yields `NOT_APPLICABLE`. `conformity` remains `NOT_ASSESSED`. Publication references identify review topics.
