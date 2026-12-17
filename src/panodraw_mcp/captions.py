"""Measured title-cell formatting shared by the writer and file reader."""

from dataclasses import dataclass

from .typography import fit, text_width

CELL_WIDTH = 125
SEPARATOR = " · "


@dataclass(frozen=True)
class Caption:
    lines: list[str]
    overflow: bool = False


def _width(value):
    return text_width(value, 2.5)


def _prefix(value, available):
    """Longest prefix that fits the physical cell, even for a single token."""
    lo, hi = 0, len(value)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _width(value[:mid]) <= available:
            lo = mid
        else:
            hi = mid - 1
    return lo


def format_caption(parts, suffix=""):
    """Reserve the continuation number. Keep whole functions when possible."""
    body = SEPARATOR.join(parts)
    full = body + suffix
    if _width(full) <= CELL_WIDTH:
        return Caption([full])
    choices = []
    for i in range(1, len(parts)):
        left, right = SEPARATOR.join(parts[:i]), SEPARATOR.join(parts[i:]) + suffix
        a, b = _width(left), _width(right)
        if max(a, b) <= CELL_WIDTH:
            choices.append((abs(a - b), i, left, right))
    if choices:
        _, _, left, right = min(choices)
        return Caption([left, right])

    # Prefer a word boundary. Split a long identifier only if necessary.
    end = _prefix(body, CELL_WIDTH)
    for i in [*(i for i in range(end, 0, -1) if body[i : i + 1].isspace()), end]:
        right = body[i:].lstrip()
        if right and _width(right + suffix) <= CELL_WIDTH:
            return Caption([body[:i].rstrip(), right + suffix])

    # Abbreviated print is always marked. The full name remains in both
    # outlines and the sheet index. A literal middle dot is not a function.
    if len(parts) > 1:
        count = f" (+{len(parts) - 2})" if len(parts) > 2 else ""
        return Caption(
            [
                fit(parts[0], 2.5, CELL_WIDTH - _width(count)) + count,
                fit(parts[-1], 2.5, CELL_WIDTH - _width(suffix)) + suffix,
            ],
            True,
        )
    tail = _prefix(body[::-1], CELL_WIDTH - _width("..." + suffix))
    if not tail or not end:
        raise ValueError("DOCUMENT_CELL_TOO_NARROW")
    return Caption([body[:end].rstrip(), "..." + body[-tail:].lstrip() + suffix], True)
