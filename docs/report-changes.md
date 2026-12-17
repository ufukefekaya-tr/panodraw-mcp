# Report and revision traces

`reports` reads the current project. It takes a list name, a zero-based offset and a limit from 1 to 1000. Every response identifies the current model by SHA-256. Verify that hash across pages. For a new revision, start pagination again.

| Name | One row represents | How to follow the connection |
| --- | --- | --- |
| `bom` | One device, including one item per terminal position | Enclosure, tag, model and part source. A boundary is outside the bill. Cable assemblies have a separate list. |
| `wires` | One physical conductor | Stable ID, ordered endpoints, printed wire number, net, potential and cable/core identities. Equal potentials do not collapse rows. |
| `terminals` | One physical position | Both sides have explicit status and count. Match the ordered IDs on each side to the wire rows. An empty side has count zero and status OPEN. |
| `cables` | One cable assembly | Ordered conductor IDs or connector link IDs, endpoint captions, all core IDs and separate spare and unassigned sets. |
| `cores` | One declared core | State, cable tag, wire ID, printed number and endpoints. A missing core declaration never creates a numbered conductor. |
| `io` | One logical channel | Physical PLC endpoint, address and its source, adjacent wires, declared terminal and the outer side's next endpoints. |
| `network` | One declared segment | Protocol, cable and ordered connectors. Each encoder assembly is one segment. |

An optional eighth table, `module_bus`, describes local module order. It creates no physical conductor. A connector link appears in the cable and network schedules. A conductive fieldbus can also have individual wire and core records. The states CONNECTED, PROPOSED, MIXED and OPEN describe recorded connections. They do not certify terminal capacity, ratings or field installation. A distinct second wire on the same pin pair in V2 requires separate declared core assignments. Two printed numbers alone cannot prove two physical leads.

For I/O rows with a declared terminal, the PLC must reach the inner side without reaching the outer side through a bypass. A broken or bypassed assignment returns `INVALID_TERMINAL_PATH` and omits the unrelated outer wire IDs and targets. A missing connection stays open. A route that depends on an intermediate proposal cannot appear as connected.

## Compare revisions

1. Save the SHA-256 returned by the last project operation before making a change.
2. Request `revision` with `operation="diff"` and `older_sha256`. The response contains direct model changes in `changes` and downstream effects in `report_changes`. Each list contains added, removed and changed row IDs. The fields map names changed columns for each surviving ID.
3. Pass the same `older_sha256` to `reports` to page through the affected rows of a single list. Each row carries `id`, `change`, `fields`, `before` and `after`. Added rows have a null before value. Removed rows have a null after value.
4. After reconnecting, compare both returned hashes. Only revisions in the validated project history are eligible. A restore creates another revision. Equal report values can therefore have different model hashes.

For example, changing the PLC tag can update the device on the bill, the starting endpoint on a wire, the internal terminal target and the physical endpoint on a channel. The underlying wire ID and printed number remain stable. These comparisons project both stored models using the current report schema. To check a previously exported file use its original build manifest and the corresponding engine.

Use JSON for typed comparisons. CSV output keeps formula-like captions inert by prefixing an apostrophe. In a V2 terminal plan, additional leads get additional rows. Only the first row for an empty side shows OPEN or AÇIK. Original V1 plans retain the repeated caption on each lead row.
