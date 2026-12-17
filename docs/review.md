# Independent drawing review

Use the same `review` actions over MCP and the CLI. This is automated review of a local draft.
The package verifies external receipts. It does not provide an issuer, run the reviewers, sign
their output, grant engineering approval or authorize construction.

## Workflow

* `start` takes a new goal ID and objective. Only `all_sheets` coverage is supported.
  Resume with `status`. Use the latest `state_sha256` as `expected_state_sha256` for
  every mutation after the first start.
* `submit` takes `candidate` containing `designer`, `build_id` and `manifest_sha256`.
  Verify a current build first. A single active candidate receives a fresh 256-bit
  nonce, a `challenge` and a `challenge_sha256`. A replacement for the same model
  while pending is refused. A model edit makes the old candidate stale.
* `decide` takes a `decision` for the exact manifest. A reviewer can raise an unsigned
  `RED` with actual PDF and DXF references. This can only add or preserve blockers.
  `ACCEPT` requires two separately attested invocations for one challenge.
  One vote stays `PENDING`. Neither review status nor project status shows the
  first reviewer's identity, checklist or vote.
* `status` returns the goal, outstanding findings, challenge, validation summary and
  next step. `project status` and `verify` also report the current review state.
  Active acceptance is rechecked against the key, artifacts, signed receipts and
  model. Missing trust, changed evidence or a failed check invalidates acceptance.
  The only accepted state is `ACCEPTED_REVIEW_DRAFT` for that exact manifest.
  Start a subsequent goal under a new ID, preserving the earlier goal.

Each project stores its working record in `review-v2.json`. A v1 `review.json` is
read-only and displays `LEGACY_UNVERIFIED`. Starting v2 explicitly with its state
hash carries over outstanding findings and preserves the old file. Local JSON is
not an append-only audit service. The launcher must maintain its own record of
consumed challenges and runs, isolate workers from this state and reject rollback.

## Continue after a rejection

1. Record each issue as a stable major or blocker ID, with its page evidence,
   description and acceptance test. A `RED` keeps the goal open as `REQUIRES_REVISION`.
2. Revise the source or renderer and verify a new build. An archive rename alone
   cannot clear a finding. For wire routing, `geometry_required=true` requires
   `wire_ids` on the reviewed DXF. A passing retest must show those wires on the
   reopened sheet and a change to their actual segments and sheet geometry.
   Moving a title block or changing another wire is insufficient.
3. For symbol, text, title block, source or schedule issues set `geometry_required=false`.
   These fixes may keep conductor routes unchanged. Describe the precise feature and
   acceptance condition. The independent reviewers must check that correction on
   the new package, including the referenced source or report where relevant.
4. Both invocations must return a passing `retest` with the new opened evidence
   for every outstanding ID. One reviewer cannot remove a finding. A further RED
   preserves the entire list.
5. After the third and fourth rejected rounds, the next submission requires
   `candidate.architecture`. Bind `previous_manifest_sha256` to the last rejected
   package and list all open IDs in `finding_ids`. Describe the `root_cause`,
   `design_change` and `verification`. The fifth rejected round stops automated
   resubmission with `OWNER_DECISION_REQUIRED`.

## Integrating a trusted launcher

Provision only the 32-byte Ed25519 **public** key as 64 lowercase hex characters
through the system administrator. No tool argument, workspace file or environment
variable can enroll an issuer. Without a pin, `PENDING` reports `TRUST_ROOT_UNAVAILABLE`.
A pin alone cannot produce an approval.

| Platform | Location | Local check |
|---|---|---|
| Windows | 64-bit `HKLM\SOFTWARE\PanodrawMCP\Review`, `Ed25519PublicKey` of type `REG_SZ` | The runtime account must be denied set-value, create-subkey, delete, change-permissions and take-ownership rights individually on this key and its immediate parent. Inconclusive probes fail closed. |
| Linux | `/etc/panodraw-mcp/review.pub` | Root-owned regular file and root-owned parents, no symlinks or group/other write permission. |

The administrator must protect the pin from **all** untrusted writers. Windows
probes check the process token only. Run the MCP process without administrator
privileges. Keep the signing service and private key out of the workspace,
reviewers and MCP process. Tests use ephemeral keys and mock viewer data only.

### Launcher responsibilities

1. Bind the challenge to the real designer run and to the verified package.
   Launch isolated `electrical` and `visual` workers on that same input. They may
   share a machine, OS account and model. Assign different agent, invocation,
   isolation, task and receipt IDs, independently from the designer. Keep each
   worker blind to the other output, for example by supplying read-only copies
   of the candidate artifacts and collecting both results before submission.
   The launcher vouches for actual execution and independence. Display names
   alone cannot establish this.
2. Require actual PDF and DXF inspection on each TECHNICAL sheet. Render every
   page of `TECHNICAL/drawing.pdf` at the declared 100–400 DPI using the installed
   review runtime. Store the grayscale PNG under
   `projects/<id>/review-evidence/<nonce>/<role>/sheet-0001.png` with the
   corresponding four-digit page number. For example, with a one-based page number
   and the input and output paths supplied by the launcher, use

   ```python
   from panodraw_mcp.attestation import render_review_page

   render_review_page(pdf_path.read_bytes(), page_number, dpi).save(png_path)
   ```

   Include each page's PDF, DXF and PNG SHA-256 in `opened`. The verifier also
   renders the same page locally and compares decoded pixels. Resizing or marking
   up this evidence invalidates it. Keep annotations separately. The launcher
   still attests that reviewers actually inspected the full sheet.
3. Complete each entry in `challenge.required_checks[role]` with `result` and
   `detail`. Source reconciliation, schedules, symbol identity, functional coverage,
   routing, printed legibility and page composition must pass. The remaining topics
   permit justified `NOT_APPLICABLE`. Any `FAIL` or `NOT_RUN` in a review checklist
   prevents acceptance.
4. Use the MCP input schema for `Decision` and `Invocation`. Bind the raw public key
   hash, challenge hash, role, run identities, prompt digest, UTC start and finish,
   viewer, DPI and observations in the attestation. Sign the bytes returned by
   `panodraw_mcp.attestation.signed_message` using the external service. This is
   canonical UTF-8 JSON with sorted keys, compact separators and a final LF.
   The signed object contains `scope` = `panodraw.automated-review-draft/v2`,
   `run` = the normalized attestation without `signature` and `output_sha256` =
   SHA-256 of the normalized decision without `attestation`. Include schema defaults
   and nulls. Supply the 64-byte signature in lowercase hex. Submit the two decisions
   sequentially using the latest state hash and the unchanged challenge hash.

### Validation limits

The challenge binds the project, goal, prior state, design, model, build manifest,
engine metadata, scene and full `validate all` report. The summary lists failed
rules and unassessed scopes. Any failed rule, unresolved contact phase or incomplete
power data, synthetic or absent sources, or missing continuity, file readback or
document identity pass blocks acceptance. Reviewers must reconcile actual source
documents independently. Declared manufacturer claims remain unverified in the
engine. Other unassessed checks stay `NOT_RUN` even when automated review succeeds.
`conformity` remains `NOT_ASSESSED`. Engineering approval and manufacturing release
remain false.

## Composed sheets

Add `diagrams` with the ordinary `design` upsert contract. Read the JSON schema through `project`. Available compositions cover drive power, transformer heating, relay outputs, field inputs, two-device paths, DC supplies and consumers, and terminal distribution. Map each role to source-backed ports, device functions and feedthrough terminals. The composer follows actual conductor edges. It rejects mismatched references, missing conductors and wired ports declared open. Contacts and windings remain symbol geometry. Bent conductors keep one physical wire ID.

Set `profile.require_functional_controls` for a project requiring actual control schematics. The renderer reports device functions, field loads, sensors and PLC channels missing from composed drawings. `drawing plan` identifies any remaining wiring sheets and `verify` counts composed sheets. Declared open field and relay terminals have to be unwired in the model. TECHNICAL uses a ruled title block, drafting-style DINish lettering and explicit signal identifiers. The project profile can record the installation and drawing originator. PDF embeds the fonts. DXF selects editable text styles and includes the TTF files next to the drawings; configure the CAD viewer to find the bundled fonts. The documented contact form and electrical arrangement determine the glyph. An electrical solenoid depiction needs no pneumatic spool or port assignments.
