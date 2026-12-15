# Validation coverage

The implemented rule set is `panodraw.functional/v1`. The return status distinguishes `PASS`, `FAIL`, `NOT_RUN` and `NOT_APPLICABLE`. CLI checks return a nonzero code for a failed or unrun requested check.

| Rule | Implementation |
|---|---|
| Canonical graph | Strict typed input, stable identities, existence and ownership of referenced objects, unique wire numbers, net assignment and potential roles |
| Field I/O | Wired active ports and continuity to the assigned inner terminal side with a wired outer side |
| Documents | Both views carry the same wire identities, actual conductor endpoint records, vector PDF, visible DXF lines and reversible internal references |
| Engineering evidence | Open inputs identified |
| Machine safety, physical layout and protection qualification | NOT_RUN |
| Manufacturing release | NOT_RUN |

For a conforming product, rule profiles need licensed normative sources, clause-level applicability, calibrated hardware data and qualified review. IEC 61082-1 documentation, IEC 81346-1 reference designation and IEC 60204-1 machine electrical equipment are tracked areas for that work. This implementation has its own document and graph rules.

General release also needs independent use from a clean installation, industrial comparison of the rendered sheets and broader circuit-family coverage.
