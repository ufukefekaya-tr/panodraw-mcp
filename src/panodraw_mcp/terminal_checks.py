"""Read-only checks of terminal legends. A caption never supplies a missing rating."""

import re
from collections import defaultdict
from unicodedata import normalize

from .model import index
from .project_codec import decode_project, parse_record
from .store import digest


def _key(text):
    return "".join(normalize("NFKC", text).upper().split()).replace("−", "-")


def role_conflict(text, role):
    """Recognize whole, unambiguous captions. Do not scan pin names for substrings."""
    caption = _key(text)
    voltage = r"[+-]?\d+(?:[.,]\d+)?V"
    phase = caption in {"L", "L1", "L2", "L3"}
    ac = bool(re.fullmatch(rf"(?:AC{voltage}|{voltage}(?:AC|~|∿))", caption))
    dc = bool(
        re.fullmatch(
            rf"(?:DC{voltage}|{voltage}(?:DC|⎓)|[+-]\d+(?:[.,]\d+)?V)", caption
        )
    )
    if role in {"line", "neutral"} and dc:
        return "DC_LABEL_ON_AC_ROLE"
    if role == "line" and caption == "N" or role == "neutral" and phase:
        return "LINE_NEUTRAL_LABEL_SWAP"
    if role in {"positive", "return"} and (phase or caption == "N" or ac):
        return "AC_LABEL_ON_DC_ROLE"
    if role in {"positive", "return", "line", "neutral"} and caption == "PE":
        return "PE_LABEL_ON_POWER_ROLE"
    if role == "pe" and (
        phase or caption == "N" or ac or dc or re.fullmatch(voltage, caption)
    ):
        return "POWER_LABEL_ON_PE_ROLE"
    return None


def _sides(project, proposals):
    strips = index(project, "strips")
    ports = index(project, "ports")
    connected = defaultdict(set)
    for w in project.wires:
        for pin in (w.a, w.b):
            connected[pin].add(w.id)
    for t in sorted(project.terminals, key=lambda x: x.id):
        for side in ("inner", "outer"):
            pin = ports[getattr(t, side)]
            yield (
                pin,
                dict(
                    terminal=t.id,
                    enclosure=strips[t.strip].enclosure,
                    strip=t.strip,
                    side=side,
                    port=pin.id,
                    role=pin.role,
                    position=f"{strips[t.strip].tag}:{t.position}",
                    wires=sorted(connected[pin.id] - proposals),
                    proposed_wires=sorted(connected[pin.id] & proposals),
                ),
            )


def _archived(workspace, project):
    # Workspace.read already audited the migration. Read only the three fixed
    # paths again and pin each payload to that exact revision against swaps.
    migration = getattr(project, "migration", None)
    if not migration or not migration.mapping_sha256:
        return

    def read(name, expected):
        raw = workspace.inside("projects", project.id, "migration", name).read_bytes()
        if digest(raw) != expected:
            raise ValueError("MIGRATION_AUDIT_MISMATCH")
        return raw

    original = decode_project(read("v1.json", migration.source_sha256))
    source = parse_record(read("source.json", migration.bundle_sha256))
    walk = parse_record(read("crosswalk.json", migration.crosswalk_sha256))
    sides = {
        "/ports/" + pin.id: info
        for pin, info in _sides(original, project.proposed_wires)
    }
    for pointer, row in sorted(walk["external"]["values"].items()):
        if row["disposition"] not in {"mapped", "alias"} or row["target"] not in sides:
            continue
        # Use exact JSON pointer traversal for arrays and escaped object keys.
        value = source
        for part in pointer[1:].split("/"):
            key = part.replace("~1", "/").replace("~0", "~")
            value = value[int(key)] if isinstance(value, list) else value[key]
        if isinstance(value, dict):
            yield (
                dict(
                    **sides[row["target"]],
                    pointer=pointer,
                    disposition=row["disposition"],
                    source_sha256=row["source_sha256"],
                ),
                value,
            )


def _position(text):
    # Only trim separator padding. Never collapse two different terminal IDs.
    return tuple(part.strip() for part in normalize("NFC", text).rsplit(":", 1))


def _archived_fields(old, info):
    """Yield one comparison per recognizable field, retaining unknown side tokens."""
    display = old.get("display_role")
    if (
        isinstance(display, str)
        and display.strip()
        and old.get("display_role_is_physical_pin") is not True
    ):
        yield "display_role", display, role_conflict(display, info["role"])

    sides = {"IN": "inner", "INNER": "inner", "OUT": "outer", "OUTER": "outer"}

    def compare_side(value):
        name = sides.get(value.strip().upper())
        if not name:
            return "ARCHIVED_SIDE_UNRECOGNIZED"
        return "ARCHIVED_TERMINAL_SIDE" if name != info["side"] else None

    marker = old.get("terminal_side")
    if isinstance(marker, str) and marker.strip():
        yield "terminal_side", marker, compare_side(marker)

    expected = _position(info["position"])
    for key in ("project_terminal_label", "connection_label"):
        declared = old.get(key)
        if not isinstance(declared, str) or not declared.strip():
            continue
        tag, separator, suffix = declared.rpartition("/")
        if not separator or ":" in suffix:
            tag, separator = declared, ""
        pos = _position(tag)
        # A connection label can be a device alias instead of a strip address.
        if key == "connection_label" and (len(pos) != 2 or pos[0] != expected[0]):
            continue
        if len(pos) != 2 or not all(pos):
            yield key, tag, "ARCHIVED_POSITION_UNRECOGNIZED"
            continue
        yield key, tag, "ARCHIVED_TERMINAL_POSITION" if pos != expected else None
        if separator:
            yield key, suffix, compare_side(suffix)


def terminal_checks(workspace, project):
    """Return a compact rule summary and separately pageable conflicting labels."""
    findings = []
    rules = []

    def check(scope, code, count):
        relevant = [r for r in findings if r["scope"] == scope]
        rules.append(
            dict(
                code=code,
                status="FAIL" if relevant else "PASS" if count else "NOT_APPLICABLE",
                objects=sorted({r["port"] for r in relevant}),
                checked=count,
                conflicts=len(relevant),
                detail="Explicit terminal legend comparisons only. Inspect project evidence section terminal_conflicts.",
            )
        )

    count = 0
    for pin, info in _sides(project, project.proposed_wires):
        count += 1
        code = role_conflict(pin.label, pin.role)
        if code:
            findings.append(
                dict(
                    **info, scope="model", code=code, field="label", observed=pin.label
                )
            )
    check("model", "TERMINAL_LABEL_CONSISTENCY", count)

    count = 0
    for info, old in _archived(workspace, project):
        for field, observed, code in _archived_fields(old, info):
            count += 1
            if code:
                findings.append(
                    dict(
                        **info,
                        scope="archive",
                        code=code,
                        field=field,
                        observed=observed,
                    )
                )
    check("archive", "ARCHIVE_TERMINAL_LABEL_CONSISTENCY", count)
    return rules, findings
