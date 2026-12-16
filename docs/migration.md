# Project migration and source reconciliation

Use the same `project` requests over the CLI or MCP. Read `operation: "schema"` for `project_v2`, `mapping` and `commands`. New projects can select `project_version: "v2"` on creation. Existing v1 files and revisions retain their original bytes and hashes.

## Make a separate copy

1. Read the source project's current `model_sha256`. Choose an unused destination ID.
2. Call `project` with `operation: "migration_preview"`, source `project_id`, `target_project_id`, `expected_sha256` and, when applicable, `bundle_id`. Preview checks the source revision chain and writes no project.
3. Review the counts, unresolved questions and proposed changes. Call `operation: "migrate"` with the same arguments and the returned `plan_sha256`. The workspace lock protects final checks and publication. A changed source, different mapping, mismatched plan or existing destination prevents publication.
4. Call `operation: "migration_audit"` with the destination `project_id`. The new history starts at revision 1. Its immutable origin points to the prior project ID, revision and source digest. Old reviews, builds and approvals remain with the original project. Review the new draft separately.
5. Read `project status`, `connectivity` and `validate` with scope `all`. A later destination revision makes the original comparison historical. The audit can still verify the original import.

## Optional reference bundle

Place source bytes at `imports/<bundle_id>/source.json` and a mapping at `imports/<bundle_id>/mapping.json` under the workspace. These files and the v1 snapshot are copied into the destination's private `migration` directory. Keep the data under the same access controls as the source. The importer never follows paths named by an imported document.

A minimal archive-only mapping for a source with a single `notes` key has this form. Supply the actual SHA-256 of the file bytes.

```json
{
  "schema_version": "panodraw.mapping/v1",
  "source_sha256": "<64 lowercase hexadecimal characters>",
  "rows": [
    {"pointer": "/notes", "disposition": "archived", "reason": "Historical notes"}
  ]
}
```

Set `document_source` to a v1 source ID to require its recorded document hash to match the source bytes. Without that binding the comparison remains unbound. A SHA-256 match establishes byte identity only.

- Each source subtree, including an empty array or object, must be covered once. Use canonical JSON Pointers, escaping `~` and `/` as `~0` and `~1`. The whole root cannot count as one record. A parent and its child cannot both claim the same data.
- A `mapped` row names an object by stable target pointer such as `/ports/input1`. Multiple originals can reach that target through explicit `alias` rows with one primary. `archived`, `unresolved` and `proposed` rows have no live target. Every row needs a reason.
- Typed `expect` records compare wire endpoint pointers and the connected segment chain, pin owner and binding data, proposed network endpoints or archived net intents. Other mappings remain declarations. The crosswalk hashes source values, target objects and the mapping decisions. An archive integrity result never confers engineering approval.
- `source_classes` can mark a source as derived, reference or user decision. Record source gaps using `requirements`. An imported pin claim retains its document digest, locator and open state. Original manufacturer evidence still needs independent review.
- Proposed interfaces stay outside the installed graph and network schedule. A proposal checks its endpoint membership. Its protocol remains a declaration. Unconnected source nets remain available as intents without generated wires.
- On v2 projects, the `design` command `{"op":"declarations","value":{...}}` replaces the editable set of proposals, source questions, classes and capacity declarations. Imported records remain immutable. Preserve other editable entries when replacing the set.
- A terminal bridge is excluded from the external wire count only when identified by the import's typed wire comparison. Multiple terminations need independent capacity review. A caller-supplied limit can expose a contradiction but cannot qualify a termination.

Unresolved requirements, proposals, unreviewed source relationships and missing capacity evidence remain visible to validation and the review gate. Migration never infers commissioned hardware, physical PLC assignments or manufacturing authority.
