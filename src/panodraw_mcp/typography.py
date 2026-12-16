"""Shared print metrics for deterministic CAD and PDF typography."""

from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

import reportlab
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont

FONT = "PanodrawVera"
FONT_PATH = Path(reportlab.__file__).parent / "fonts" / "Vera.ttf"
TECHNICAL_FONT = "PanodrawDINish"
TECHNICAL_FONT_PATH = Path(__file__).with_name("fonts") / "DINish-Regular.ttf"
TECHNICAL_FONT_LICENSE = TECHNICAL_FONT_PATH.with_name("DINish-OFL.txt")

FONT_FILES = {FONT: FONT_PATH, TECHNICAL_FONT: TECHNICAL_FONT_PATH}
PAGE_FONT = ContextVar("panodraw_font", default=FONT)


@contextmanager
def drawing_font(font: str):
    token = PAGE_FONT.set(font)
    try:
        yield
    finally:
        PAGE_FONT.reset(token)


def ensure_font(font=None):
    font = font or PAGE_FONT.get()
    if font not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(font, str(FONT_FILES[font])))
    return pdfmetrics.getFont(font).face


def text_face(text: str, font: str | None = None) -> str:
    choice = font or PAGE_FONT.get()
    missing = {ch for ch in text if ord(ch) not in ensure_font(choice).charToGlyph}
    if missing and choice != FONT:
        choice = FONT
        missing = {ch for ch in text if ord(ch) not in ensure_font(choice).charToGlyph}
    if missing:
        raise ValueError(f"FONT_UNSUPPORTED_GLYPH {''.join(sorted(missing))}")
    return choice


def text_width(text: str, cap_height: float, font: str | None = None) -> float:
    name = text_face(text, font)
    return pdfmetrics.stringWidth(
        text, name, cap_height * 1000 / ensure_font(name).capHeight
    )


def fit(text: str, height: float, width: float) -> str:
    if text_width(text, height) <= width:
        return text
    end = len(text)
    while end and text_width(text[:end] + "...", height) > width:
        end -= 1
    if not end:
        raise ValueError("DOCUMENT_CELL_TOO_NARROW")
    return text[:end].rstrip() + "..."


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
