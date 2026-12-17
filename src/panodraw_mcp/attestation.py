"""External orchestrator receipts. No signing keys or issuer enrollment in this process."""

from __future__ import annotations

import os
import re
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from threading import Lock
from typing import Annotated, Literal
from unicodedata import normalize

import pypdfium2 as pdfium
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from PIL import Image
from pydantic import Field
from pypdf import PdfReader

from .model import Digest, Key, Record, Text
from .store import Workspace, digest, json_bytes

TOPICS = {
    "electrical": (
        "source_reconciliation",
        "protection_types",
        "safety_interfaces",
        "supplies_and_returns",
        "io_and_networks",
        "terminal_capacity",
        "schedules",
    ),
    "visual": (
        "symbol_identity",
        "functional_coverage",
        "references_and_zones",
        "routing",
        "printed_legibility",
        "page_composition",
    ),
}
Role = Literal["electrical", "visual"]
REQUIRED_PASS = frozenset(
    {
        "source_reconciliation",
        "schedules",
        "symbol_identity",
        "functional_coverage",
        "routing",
        "printed_legibility",
        "page_composition",
    }
)
Stamp = Annotated[
    str, Field(pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z$")
]


def utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def identity(name: str) -> str:
    return " ".join(normalize("NFKC", name).casefold().split())


def _windows_pin(reg) -> str:
    parent = r"SOFTWARE\PanodrawMCP"
    path = parent + r"\Review"
    view = reg.KEY_WOW64_64KEY
    root = reg.HKEY_LOCAL_MACHINE
    with reg.OpenKey(root, path, 0, reg.KEY_READ | view) as key:
        pin, kind = reg.QueryValueEx(key, "Ed25519PublicKey")
        if kind != reg.REG_SZ:
            raise ValueError("TRUST_ROOT_INVALID")
        # The reviewer process must not be able to reconfigure the pin or its
        # parent. Probe individual rights, not their union. Do not modify HKLM.
        delete, write_dac, write_owner = 0x10000, 0x40000, 0x80000
        for subkey in (parent, path):
            for flag in (
                reg.KEY_SET_VALUE,
                reg.KEY_CREATE_SUB_KEY,
                delete,
                write_dac,
                write_owner,
            ):
                try:
                    with reg.OpenKey(root, subkey, 0, flag | view):
                        raise ValueError("TRUST_ROOT_WRITABLE")
                except PermissionError as exc:
                    if getattr(exc, "winerror", None) != 5:
                        raise ValueError("TRUST_ROOT_ACCESS_UNVERIFIED") from exc
    return pin


def authority_key() -> bytes | None:
    """A machine-admin pin, never accepted from a workspace, environment or tool call."""
    try:
        if os.name == "nt":
            import winreg

            pin = _windows_pin(winreg)
        elif os.name == "posix":
            path = Path("/etc/panodraw-mcp/review.pub")
            for entry in (*reversed(path.parents), path):
                info = entry.lstat()
                if entry.is_symlink() or info.st_uid != 0 or info.st_mode & 0o022:
                    raise ValueError("TRUST_ROOT_UNSAFE")
            if not path.is_file():
                return None
            pin = path.read_text(encoding="ascii").strip()
        else:
            return None
        if re.fullmatch("[0-9a-f]{64}", pin) and pin != "0" * 64:
            return bytes.fromhex(pin)
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError) as exc:
        raise ValueError("TRUST_ROOT_ACCESS_UNVERIFIED") from exc
    raise ValueError("TRUST_ROOT_INVALID")


class Observation(Record):
    result: Literal["PASS", "NOT_APPLICABLE", "FAIL", "NOT_RUN"]
    detail: Text


class Invocation(Record):
    """Signed by the trusted launcher after a real isolated invocation has returned."""

    authority_sha256: Digest
    challenge_sha256: Digest
    role: Role
    designer_invocation_id: Key
    designer_agent_id: Key
    agent_id: Key
    invocation_id: Key
    isolation_id: Key
    task_id: Key
    receipt_id: Key
    prompt_sha256: Digest
    started_utc: Stamp
    completed_utc: Stamp
    viewer: Text
    dpi: Annotated[int, Field(ge=100, le=400)]
    observations: dict[Key, Observation]
    signature: Annotated[str, Field(pattern=r"^[0-9a-f]{128}$")]


def signed_message(proof: Invocation, decision: dict) -> bytes:
    return json_bytes(
        {
            "scope": "panodraw.automated-review-draft/v2",
            "run": proof.model_dump(mode="json", exclude={"signature"}),
            "output_sha256": digest(json_bytes(decision)),
        }
    )


def verify_run(proof: Invocation, decision: dict, challenge: dict, key: bytes) -> None:
    if (
        proof.challenge_sha256 != digest(json_bytes(challenge))
        or proof.authority_sha256 != digest(key)
        or identity(proof.agent_id) == identity(proof.designer_agent_id)
        or identity(proof.invocation_id) == identity(proof.designer_invocation_id)
    ):
        raise ValueError("REVIEW_INVOCATION_MISMATCH")
    try:
        Ed25519PublicKey.from_public_bytes(key).verify(
            bytes.fromhex(proof.signature), signed_message(proof, decision)
        )
    except InvalidSignature as exc:
        raise ValueError("REVIEW_SIGNATURE_INVALID") from exc
    if not (
        datetime.fromisoformat(challenge["issued_utc"])
        <= datetime.fromisoformat(proof.started_utc)
        <= datetime.fromisoformat(proof.completed_utc)
        <= datetime.now(UTC)
    ):
        raise ValueError("REVIEW_INVOCATION_TIME_INVALID")
    if set(proof.observations) != set(TOPICS[proof.role]) or (
        decision["verdict"] == "ACCEPT"
        and any(
            obs.result in {"FAIL", "NOT_RUN"}
            or (topic in REQUIRED_PASS and obs.result != "PASS")
            for topic, obs in proof.observations.items()
        )
    ):
        raise ValueError("REVIEW_CHECKLIST_INCOMPLETE")


def independent(first: Invocation, second: Invocation) -> None:
    if (
        first.designer_agent_id != second.designer_agent_id
        or first.designer_invocation_id != second.designer_invocation_id
        or any(
            identity(getattr(first, field)) == identity(getattr(second, field))
            for field in (
                "role",
                "agent_id",
                "invocation_id",
                "isolation_id",
                "task_id",
                "receipt_id",
            )
        )
    ):
        raise ValueError("INDEPENDENT_REVIEW_INVOCATIONS_REQUIRED")


# PDFium requires serialized access even when reviewing different projects.
_RENDER_LOCK = Lock()


def render_review_page(pdf: bytes, page_number: int, dpi: int) -> Image.Image:
    """Return the canonical grayscale raster of one verified technical page."""
    if not 100 <= dpi <= 400:
        raise ValueError("REVIEW_DPI_OUT_OF_RANGE")
    with _RENDER_LOCK, pdfium.PdfDocument(pdf) as doc:
        if not 1 <= page_number <= len(doc):
            raise ValueError("REVIEW_PDF_PAGE_INVALID")
        page = doc[page_number - 1]
        try:
            bitmap = page.render(scale=dpi / 72, grayscale=True)
            try:
                return bitmap.to_pil().convert("L")
            finally:
                bitmap.close()
        finally:
            page.close()


def verify_pages(
    workspace: Workspace, challenge: dict, proof: Invocation, opened: list
) -> None:
    """Match decoded pixels to the PDF independently of the signed file digest."""
    pid = challenge["project_id"]
    folder = workspace.build_path(pid, challenge["build_id"])
    raw_pdf = (folder / "TECHNICAL/drawing.pdf").read_bytes()
    pdf = PdfReader(BytesIO(raw_pdf))
    seen = set()
    for page in opened:
        png = workspace.inside(
            "projects",
            pid,
            "review-evidence",
            challenge["nonce"],
            proof.role,
            f"sheet-{page.page:04}.png",
        )
        if not png.is_file():
            raise ValueError("REVIEW_PNG_MISSING")
        data = png.read_bytes()
        if digest(data) != page.png_sha256:
            raise ValueError("REVIEW_PNG_HASH_MISMATCH")
        if digest(raw_pdf) != page.pdf_sha256:
            raise ValueError("REVIEW_PDF_HASH_MISMATCH")
        box = pdf.pages[page.page - 1].mediabox
        size = [float(n) * proof.dpi / 72 for n in (box.width, box.height)]
        try:
            with Image.open(BytesIO(data), formats=["PNG"]) as image:
                if any(
                    abs(dim - ref) > 1
                    for dim, ref in zip(image.size, size, strict=True)
                ):
                    raise ValueError("REVIEW_PNG_SIZE_MISMATCH")
                image.verify()
            with Image.open(BytesIO(data), formats=["PNG"]) as image:
                image.load()
                if (
                    image.mode not in {"L", "RGB"}
                    or image.is_animated
                    or "transparency" in image.info
                ):
                    raise ValueError("REVIEW_PNG_FORMAT_INVALID")
                raster = image.convert("L")
                low, high = raster.getextrema()
                if low == high:
                    raise ValueError("REVIEW_PNG_BLANK")
                fingerprint = image.size, digest(raster.tobytes())
                if fingerprint in seen:
                    raise ValueError("REVIEW_PNG_PAGE_REUSED")
                seen.add(fingerprint)
                expected = render_review_page(raw_pdf, page.page, proof.dpi)
                if (
                    image.size != expected.size
                    or image.tobytes() != expected.convert(image.mode).tobytes()
                ):
                    raise ValueError("REVIEW_PNG_CONTENT_MISMATCH")
        except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
            raise ValueError("REVIEW_PNG_INVALID") from exc
