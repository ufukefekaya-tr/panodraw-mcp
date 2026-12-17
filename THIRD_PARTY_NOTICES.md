# Third-party software

The product source is original to this repository. External ECAD projects were evaluated separately using public code and synthetic inputs.

| Runtime dependency | Use |
|---|---|
| Pydantic | Typed data validation |
| MCP Python SDK | Local stdio transport |
| ezdxf | DXF writing and readback |
| pypdf | PDF structure readback |
| [pypdfium2](https://pypi.org/project/pypdfium2/) | Independent PDF page rendering for attested review. The separately installed wheel includes PDFium and dependency notices. Retain these notices when redistributing that binary. |
| Pillow | Review PNG decoding and pixel comparison |
| cryptography | Verification of external review signatures |
| ReportLab | Vector PDF output |
| filelock | Workspace transaction lock |
| packaging | SPDX license expression validation |

Exact dependencies are recorded in `uv.lock`. The PDF renderer uses the Bitstream Vera font supplied with the installed ReportLab distribution. Its copyright and licensing terms are distributed in ReportLab's `fonts/bitstream-vera-license.txt`. Panodraw embeds PDF subsets. TECHNICAL uses [DINish Regular v4.007](https://github.com/playbeing/dinish/releases/tag/v4.007), under the SIL Open Font License 1.1. The unmodified TTF and upstream license are in `src/panodraw_mcp/fonts/`, and both font families accompany DXF exports. The DINish TTF SHA-256 is `ad45d1b0d9da9597b82e587aa54590c3f571b4254ce0ef1db6daf318cc9cc278`.
