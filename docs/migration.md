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

## Local evidence

Use the following read-only request in MCP or as JSON input to the CLI's `project` tool.

```json
{"operation":"evidence","project_id":"my-panel","section":"documents","offset":0,"limit":50}
```

The workspace owner can place an original file in `<workspace>/evidence/<lowercase SHA-256>`, with no extension. The workspace is private. Never commit it. Panodraw hashes only those regular files. It never opens a path or URL from the source reference. Links and junctions are rejected. No documents are uploaded. A source can be cited without the original file.

| Section | Result |
| --- | --- |
| `documents` | `PASS` for matching bytes, `FAIL` for a digest mismatch or non-file, `NOT_RUN` for missing bytes or digest. A derived source keeps its classification. |
| `pins` | Imported claim, cited locator, document check, current wire IDs and `BOUND`, `UNBOUND` or `OPEN_DECLARATION` on the target port. |
| `gaps` | Original migration disposition, reason and source hash, plus the current pin or imported proposal at the same source pointer in `current`. A null value means there is no exact typed match. |
| `proposals` | Proposed logical interfaces. No cable, core or installed network is created. |

Use `expected_sha256` to pin the revision. Read up to 200 rows per page. Restart pagination when `evidence_sha256` changes. Each response counts documents by source, including any shared document. A byte match establishes file identity only. A bound pin retains `DECLARED_UNVERIFIED`. The original part, locator, terminal function and field wiring require separate review. An imported claim cannot follow a different manufacturer/model, owner or source through a revision. Changing a printed device tag leaves the binding intact.

### Proposed wiring and open terminal sides

When any source fragment mapped to a wire has `connection_class` equal to `PROPOSED_INTERFACE`, that entire wire remains a design proposal. The authenticated archive supplies this fact on every read, including older migrations. Proposed routes appear in the drawing and schedules for review. The physical and functional traces exclude them. The `connectivity` inventory lists them under `proposed_wires`. Validation flags `PROPOSED_INTERFACE_WIRES` and withholds continuity credit. Other source-specific status strings require individual review.

For a project with these proposals, the wire list adds `proposed`. Terminal rows add `inner_proposed_ids` and `outer_proposed_ids`. `terminal_plan` counts sides with a proposed route separately. `OPEN` means the model contains no connection on that side. A dash on a continuation row is padding. An open side can still have an assigned control function.

### Türkçe kullanım

Klemens etiketlerini incelemek için `project` aracında `operation="evidence"` ve `section="terminal_conflicts"` kullanın. `model` satırları güncel uçlara, `archive` satırları aktarım anındaki eşlemeye aittir. Pano, şerit, sıra, iç veya dış taraf, uç, tel ve çelişen değer aynı kayıttadır. `proposed_wires` alanındaki teller öneridir. Modeli düzeltmek tarihsel kaydı değiştirmez. Kabul öncesi her iki kontrolü de inceleyin.

`gaps` satırındaki `disposition` ilk aktarım kararını korur. `current` aynı kaynak konumundaki güncel uç veya aktarılmış ağ önerisidir. Doğrudan eşleşme yoksa bu alan boş gelir. Güncel uç için `binding`, `document_check` ve `wires` alanlarını birlikte okuyun. Belgenin içeriği değişirse uç eşleşmesi korunurken belge kontrolü başarısız olabilir. `BOUND` ve `PASS` tek başına mühendislik kabulü sağlamaz.

`project` aracında `operation="evidence"` ile çalışın. Belgenin özgün baytlarını yerel çalışma alanındaki `evidence` klasöründe, küçük harfli SHA-256 değerini uzantısız dosya adı olarak kullanarak saklayabilirsiniz. `documents` belge özetlerini, `pins` uç beyanlarını, `gaps` aktarım sırasında açık kalan kayıtları, `proposals` ağ önerilerini gösterir. Belgenin eşleşmesi teknik doğruluğu veya sahadaki bağlantıyı kanıtlamaz.

Paftadaki `ÖNERİ` işareti aktarılan bir arayüz bağlantısının hâlâ karara bağlı olduğunu gösterir. Bu bağlantılar fiziksel iz sorgusuna katılmaz. Klemens planındaki `AÇIK` o tarafta model bağlantısı bulunmadığını gösterir. Kanalın yedek olduğu sonucuna varılamaz. Bir klemense birden fazla tel geliyorsa devam satırının boş tarafında kısa çizgi kalır.
