"""Shared print metrics for the deterministic drawing and exporters."""

from pathlib import Path

import reportlab
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

FONT = "PanodrawVera"
FONT_PATH = Path(reportlab.__file__).parent / "fonts" / "Vera.ttf"


def ensure_font():
    if FONT not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(FONT, str(FONT_PATH)))
    return pdfmetrics.getFont(FONT).face


def text_width(text: str, cap_height: float) -> float:
    face = ensure_font()
    if missing := sorted({ch for ch in text if ord(ch) not in face.charToGlyph}):
        raise ValueError(f"FONT_UNSUPPORTED_GLYPH {''.join(missing)}")
    return pdfmetrics.stringWidth(text, FONT, cap_height * 1000 / face.capHeight)


def wrap(text: str, height: float, width: float) -> list[str]:
    lines = []
    line = ""
    for word in text.split():
        candidate = " ".join(part for part in (line, word) if part)
        if text_width(candidate, height) > width and line:
            lines.append(line)
            line = word
        else:
            line = candidate
    if line:
        lines.append(line)
    return lines
