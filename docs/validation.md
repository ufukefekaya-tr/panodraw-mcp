# Validation coverage

The rule result distinguishes `PASS`, `FAIL`, `NOT_RUN` and `NOT_APPLICABLE`. The CLI returns a nonzero code for a failed or unrun requested check.

| Scope | Executable checks |
|---|---|
| Project validation | Typed identities, referenced objects, distinct physical wire numbers, terminal direction, net continuity and device functions |
| Network templates | Connector compatibility, directed EtherCAT port pairing, separate D1/D0/common lanes, linear serial segments and cable ownership |
| Verified drawings | Conductors and connector links read from distinct DXF layers, visible labels and symbols, PDF links, physical page dimensions, and parity with the model and schedules |
| IEC design and document review | Rules below, with explicit status and evidence basis |
| Physical panel layout, safety and release | NOT_RUN |

Use `validate` with `scope: "iec"` for `panodraw.iec-machine-review/v1`. Supply `build_id` to evaluate the current revision together with its verified TECHNICAL PDF and DXFs.

| Publication and clause | Implemented check | Remaining evidence |
|---|---|---|
| [IEC 61082-1:2014](https://webstore.iec.ch/en/publication/4469) 4.4, 5.1, 5.4, 5.6, 5.7 | Model-bound document and page ID, paper frame, measured lettering and label fit on exported pages | Full document presentation review |
| IEC 61082-1 5.8, 5.9 | Reciprocal labels, page-zone geometry and PDF destinations read from artifacts | Applicability to each external reference |
| IEC 61082-1 5.12 | NOT_RUN | Normative symbol selection and presentation against [IEC 60617](https://webstore.iec.ch/en/publication/2723) |
| [IEC 81346-1:2022](https://webstore.iec.ch/en/publication/64021) 5, 6 | Normalized printed identity uniqueness within the same declared location, including terminal designation | Full project aspect and classification structure |
| [IEC 60204-1:2016+AMD1:2021](https://webstore.iec.ch/en/publication/71256) 8.2, 18 | Documented conductive paths from declared equipment PE ports to a source PE | Equipment applicability, sizing, installation and measured continuity |

The composed control and field drawings use original functional glyphs. [IEC drawing guidance](https://www.iec.ch/standards-development/graphics-figures#diagrams) points to the [IEC 60617 symbol database](https://webstore.iec.ch/en/publication/2723) and IEC 61082-1. A licensed symbol-by-symbol conformity review remains outstanding.

`evaluated_status` summarizes the rules Panodraw could evaluate. The IEC profile reports `NOT_RUN` for overall qualification when unassessed rules remain and `FAIL` when a checked rule fails. `conformity` remains `NOT_ASSESSED`. The publication references identify engineering topics covered by the checks. Full conformity requires the licensed standards, project documentation and physical verification.
