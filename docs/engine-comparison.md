# ECAD engine evaluation

The initial comparison used synthetic equivalents of a 24 V supply branch with separate physical wire numbers, a feedthrough terminal on a PLC input and a three-phase motor. Each candidate received its native data model. Page counts reflect the inputs and profiles used.

| Candidate | Observed results | Decision |
|---|---|---|
| [Uniwire 0.1.9](https://pypi.org/project/uniwire/0.1.9/) | The Windows trial exported the I/O and terminal data. Its wire schedule omitted two of ten expected conductors. DXF was unsupported. The two-page PDF contained three internal links. A separate `check` found an invalid PLC port. | Keep its PDF and I/O behavior as a comparison. |
| [Thermite 0.3.0-alpha.2](https://github.com/BlackettApplied/ThermiteSchematics/releases/tag/v0.3.0-alpha.2) | With Bun 1.4.2, the Windows trial preserved six selected wire numbers, exported five schedules and generated an identical eight-page PDF twice with 18 internal links. Invalid PLC assignment blocked validation and I/O export. DXF was unsupported. | Compare conductor, report and validation behavior. |
| [KoperCAD 334c5bd](https://github.com/Herepiggypiggypiggy/KoperCad/commit/334c5bdcba82101f1812635e5c789020338f1183) | Source inspection found net-level numbering through feedthrough terminals and forks. Native execution of this commit was unavailable in the trial environment. | Keep native CAD and DXF as a future candidate once a pinned runtime is available. |
| Panodraw alpha | The local example emits vector PDF, DXF and schedules from a single graph. A separate readback checks canonical wire endpoints and geometry. | Continue native Python renderer for the local alpha. |

These experiments establish particular feature and loss-of-identity results. They do not rank all engines or evaluate their standards conformity. The strongest evidence for keeping local rendering is the mandatory DXF and physical-wire contract. An optional exporter should pass the same published regression scenarios before shipping.

## Follow-up with an executable comparison

The follow-up ran [KoperCAD at 63fb16a](https://github.com/Herepiggypiggypiggy/KoperCad/commit/63fb16a49d94813ab997ec68fe81470ce4156fd2) against five matched synthetic designs. The numbers below refer to the local comparison adapter and the Panodraw candidate before the later distribution changes.

| Measurement | Panodraw | KoperCAD adapter |
|---|---:|---:|
| Physical wire numbers traced in PDF, DXF and CSV | 87/87 | 87/87 |
| Visual checks on starter, conveyor, drive, heater and relay | 27/30 | 23/30 |
| Cases preserving endpoints and numbers through a device rename | 5/5 | 5/5 |
| Cases supporting undo after reopening | 5/5 | 0/5 |
| Duplicate tag, missing pin and duplicate conductor rejected | 15/15 | 15/15 |

The comparison required the export to retain both physical sides of each feedthrough. The external adapter's CSV merged these identities. Its mapped drive symbol also introduced a PE connection absent from the supplied graph. Its checker produced eight diagnostics on physical wire numbers sharing a net. Panodraw kept the separate physical identities.

The local adapter supplied coordinates and routing to KoperCAD. Its automatic layout remains unmeasured. The identity requirement disqualified that adapter before aggregate scoring. No external engine code was imported. A future adapter can be tested with the same requirements.
