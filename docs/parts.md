# Looking up manufacturer terminals

Search for an edition with the MCP `catalog` tool or the CLI. Discovery is read-only.

```sh
panodraw catalog --json '{"query":"38.51.7.024.0050"}'
```

The result contains a document URL, edition and SHA-256 digest. Obtain the
[Finder 38 Series document](https://cdn.findernet.com/app/uploads/S38EN.pdf)
from the manufacturer. The documented interface is the relay **and** its
socket. See PDF pages 18, 10 and 5 for the assembly, options and terminal diagram.

Keep the original PDF bytes under `<workspace>/evidence/<sha256>` with the
digest as the entire file name. A replacement edition requires a new source
review even when its public URL is identical. The package contains factual
records and citations. Vendor PDFs and illustrations stay outside the package.

Use the following MCP `catalog` arguments on their own. The same object
works in `panodraw catalog --input lookup.json` when saved as UTF-8.

```json
{
  "part": {
    "manufacturer": "Finder",
    "order_code": "38.51.7.024.0050",
    "revision": "I-2026",
    "document_sha256": "3e53d56c56bd127e8da9e206e1ba4b97fd6f8145a5ac5ff75eb93dcdf89c100c"
  }
}
```

The service opens only a digest-named file in the workspace. It checks the
bytes on every call. A missing document yields `NOT_RUN`. A different edition,
code, manufacturer or digest yields `FAIL`. Neither result includes terminals.

A successful answer includes the connector, terminal identifier, electrical
role and page location. The citation describes the position on the diagram.
Use the exact socket designation when reading terminal names. Internal bare
relay pins can differ. The result never writes a project or assigns wiring.
Confirm the installed equipment separately before proposing a model change.

## Coverage

| Order code | Documented points | Scope |
| --- | ---: | --- |
| [38.51.7.024.0050](https://cdn.findernet.com/app/uploads/S38EN.pdf#page=5) | 5 | One changeover pole and the socket input |
| [38.52.7.024.0050](https://cdn.findernet.com/app/uploads/S38EN.pdf#page=8) | 8 | Two changeover poles and the socket input |
| [ZL-RTB20-1](https://cdn.automationdirect.com/static/manuals/ziplinks/zl-rtb20-1.pdf) | 48 | Both sides of 20 feedthrough circuits |
| [C0-00DR-D](https://cdn.automationdirect.com/static/manuals/c0userm/ch2.pdf#page=40) | 18 | Built-in I/O and commons. Addresses apply to CPU position zero. |
| [GS21-10P5](https://cdn.automationdirect.com/static/manuals/gs20m/ch2.pdf#page=24) | 3 | Motor output only |
| [SV2A-2040](https://cdn.automationdirect.com/static/manuals/sureservo2manual/ch1.pdf#page=6) | 3 | Motor power phases only |
| [8042543](https://ftp.festo.com/Public/PNEUMATIC/SOFTWARE_SERVICE/Documentation/2024/EN/VUVG-G_EN.PDF#page=31) | 2 | Active coil pins only |

Read `scope`, `complete` and `unknowns` together. A partial record cannot
prove the absence of an unlisted pin. `function_group` associates terminals
on the same pole, feedthrough or I/O group. It creates no electrical edges.

## Comparing proposed terminal assignments

Keep the current `part` object above. Add a sibling `replacement` object
whose `target` has the same four identification fields for the proposed
part. Supply only links backed by an explicit change proposal.

```json
{
  "target": {
    "manufacturer": "Finder",
    "order_code": "38.52.7.024.0050",
    "revision": "I-2026",
    "document_sha256": "3e53d56c56bd127e8da9e206e1ba4b97fd6f8145a5ac5ff75eb93dcdf89c100c"
  },
  "links": [
    {"old": {"connector": "socket", "pin": "11"}, "new": {"connector": "socket", "pin": "11"}},
    {"old": {"connector": "socket", "pin": "14"}, "new": {"connector": "socket", "pin": "24"}}
  ]
}
```

This deliberately splits a changeover pole. Expect `SPLIT_FUNCTION_GROUP`.
Without links, the tool reports role shortages and lists unmapped terminals.
It never matches names automatically. A comparison can pass only the checked
terminal roles and grouping. Electrical ratings, protection, physical fit
and replacement approval remain separate.
