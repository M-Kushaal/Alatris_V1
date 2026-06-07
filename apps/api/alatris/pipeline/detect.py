"""File-type detection: extension + magic-byte signatures (Phase 1 §3.3).

Resolves a coarse ``item_type`` (email/document/transcript) and a concrete
``format`` that drives the extractor. Unknown/unsupported formats are flagged so
the caller can mark the item ``status='failed'`` with reason ``unsupported_type``.
"""

from __future__ import annotations

from dataclasses import dataclass

# format -> item_type
_FORMAT_ITEM_TYPE = {
    "eml": "email",
    "msg": "email",
    "vtt": "transcript",
    "pdf": "document",
    "docx": "document",
    "xlsx": "document",
    "image": "document",
    "txt": "document",
}
SUPPORTED_FORMATS = frozenset(_FORMAT_ITEM_TYPE)
_TEXT_FORMATS = {"eml", "vtt", "txt"}

_EXT_FORMAT = {
    "pdf": "pdf",
    "docx": "docx",
    "xlsx": "xlsx",
    "eml": "eml",
    "msg": "msg",
    "vtt": "vtt",
    "txt": "txt",
    "md": "txt",
    "csv": "txt",
    "png": "image",
    "jpg": "image",
    "jpeg": "image",
    "tiff": "image",
}


@dataclass(frozen=True)
class Detection:
    """Outcome of the detect step."""

    extension: str
    format: str  # pdf|docx|xlsx|eml|msg|vtt|txt|image|unknown
    item_type: str  # email|document|transcript (document for unknown)
    is_text: bool
    supported: bool


def file_extension(filename: str) -> str:
    _, _, ext = filename.rpartition(".")
    return ext.lower() if ext and ext != filename else ""


def _sniff(data: bytes, ext_format: str | None) -> str | None:
    """Identify a format from magic bytes; uses the extension to disambiguate zips."""
    head = data[:8]
    if head.startswith(b"%PDF"):
        return "pdf"
    if head.startswith(b"\x89PNG") or head.startswith(b"\xff\xd8\xff"):
        return "image"
    if head[:4] == b"PK\x03\x04":
        # OOXML zip container: docx vs xlsx — trust the extension.
        return ext_format if ext_format in {"docx", "xlsx"} else "docx"
    if head[:4] == b"\xd0\xcf\x11\xe0":  # OLE compound (legacy Office / .msg)
        return "msg" if ext_format == "msg" else None
    # Text-ish: look for email headers / WEBVTT.
    try:
        prefix = data[:512].decode("utf-8", errors="ignore")
    except Exception:
        prefix = ""
    if prefix.lstrip().startswith("WEBVTT"):
        return "vtt"
    if any(h in prefix for h in ("\nFrom:", "From:", "\nReceived:", "Message-ID:")):
        return "eml"
    return None


def detect(filename: str, content_type: str | None = None, data: bytes | None = None) -> Detection:
    """Detect the format/item-type. Magic bytes win when available."""
    ext = file_extension(filename)
    ext_format = _EXT_FORMAT.get(ext)

    fmt = _sniff(data, ext_format) if data else None
    if fmt is None:
        fmt = ext_format
    if fmt is None and (content_type or "").startswith("text/"):
        fmt = "txt"

    if fmt is None or fmt not in SUPPORTED_FORMATS:
        return Detection(
            extension=ext,
            format="unknown",
            item_type="document",
            is_text=False,
            supported=False,
        )

    return Detection(
        extension=ext,
        format=fmt,
        item_type=_FORMAT_ITEM_TYPE[fmt],
        is_text=fmt in _TEXT_FORMATS,
        supported=True,
    )
