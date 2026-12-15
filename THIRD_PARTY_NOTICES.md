# Third-party software

The product source is original to this repository. External ECAD projects were evaluated separately using public code and synthetic inputs.

| Runtime dependency | Use |
|---|---|
| Pydantic | Typed data validation |
| MCP Python SDK | Local stdio transport |
| ezdxf | DXF writing and readback |
| pypdf | PDF structure readback |
| ReportLab | Vector PDF output |
| filelock | Workspace transaction lock |

Exact dependencies are recorded in `uv.lock`. The PDF renderer uses the Bitstream Vera font supplied with the installed ReportLab distribution. Its copyright and licensing terms are distributed in ReportLab's `fonts/bitstream-vera-license.txt`. Panodraw uses the existing font and embeds PDF subsets.
