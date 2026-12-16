# Independent drawing review

Use the same `review` actions over MCP and the CLI. Each project stores a local `review.json`. Model history and prior build directories remain immutable.

| Operation | Inputs and result |
|---|---|
| `start` | An explicit goal ID and objective. Initial state is `AWAITING_CANDIDATE`. |
| `submit` | The new build ID, exact verified manifest SHA-256, designer identity and latest `state_sha256`. The built model must be current. Status becomes `AWAITING_INDEPENDENT_REVIEW`. |
| `decide` | An independent reviewer, exact manifest hash and the real PDF and DXF hashes from the pages opened in both profiles. A RED must have an open blocking or major finding. |
| `status` | Goal, open findings, prior rounds, next action and state hash. Project status and file verification also surface the active review. |

## Continue after a rejection

1. Record each finding with a stable ID, the reviewed page, what is wrong and a concrete acceptance test.
2. Read the open findings on resume. Change the source model or rendering engine. Build a newly named archive and verify it.
3. Submit the current manifest and ask an independent reviewer to reopen the actual PDF and DXF. For a whole-project goal, set `coverage` to `all_sheets` to require evidence from every sheet in both profiles. Include a retest for every resolved finding. Keep any remaining findings open and repeat.
4. Treat the goal as accepted when its current manifest returns `ACCEPTED_REVIEW_DRAFT`. A change of model makes the earlier candidate stale. A fresh goal uses a distinct ID and the accepted state hash, and preserves the earlier review under `prior_goals`.

Geometry findings cite plotted wire IDs. The retest must reopen the original profile on a sheet containing the same wire IDs, and the old sheet geometry must be absent from that profile. A title edit leaves that hash unchanged. The geometric guard is an input to an independent retest. It does not determine whether the changed drawing is correct. For a label-only finding, explicitly set `geometry_required` to false.

The local identities are declarations supplied by the caller. The service rejects a matching designer and reviewer identity and checks the exact manifest and artifact hashes. The reviewer must personally inspect the files. This workflow has no authentication or engineering signing authority. Draft acceptance does not authorize manufacture, commissioning or standards conformity.

## Composed sheets

Add `diagrams` with the ordinary `design` upsert contract. Read the JSON schema through `project`. Available compositions cover drive power, transformer heating, relay outputs, field inputs, two-device paths, DC supplies and consumers, and terminal distribution. Map each role to source-backed ports, device functions and feedthrough terminals. The composer follows actual conductor edges. It rejects mismatched references, missing conductors and wired ports declared open. Contacts and windings remain symbol geometry. Bent conductors keep one physical wire ID.

Set `profile.require_functional_controls` for a project requiring actual control schematics. The renderer reports device functions, field loads, sensors and PLC channels missing from composed drawings. `drawing plan` identifies any remaining wiring sheets and `verify` counts composed sheets. Declared open field and relay terminals have to be unwired in the model. TECHNICAL uses a ruled title block, drafting-style DINish lettering and explicit signal identifiers. SIMPLE keeps the device and wire identities, uses a compact title block and omits repeated signal aliases where the numbered wire and PLC channel identify the connection. The project profile can record the installation and drawing originator. PDF embeds the fonts. DXF selects editable text styles and includes the TTF files next to the drawings; configure the CAD viewer to find the bundled fonts. The documented contact form and electrical arrangement determine the glyph. An electrical solenoid depiction needs no pneumatic spool or port assignments.
