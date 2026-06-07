"""File-type detection: the first pipeline step.

Maps a filename / content-type to a coarse ``item_type`` and whether the bytes
are directly text-extractable. This is deterministic and model-free; the
classifier (model call) refines sub-type and data-layer later.
"""

from __future__ import annotations

from dataclasses import dataclass

# Extensions whose bytes are UTF-8 text we can read directly.
_TEXT_EXTS = {
    "txt",
    "md",
    "markdown",
    "csv",
    "json",
    "html",
    "htm",
    "eml",
    "vtt",
    "srt",
}
# Extensions that strongly imply an email.
_EMAIL_EXTS = {"eml", "msg"}
# Extensions that strongly imply a meeting transcript.
_TRANSCRIPT_EXTS = {"vtt", "srt"}
# Binary document formats that need a parser / vision fallback.
_DOC_EXTS = {"pdf", "doc", "docx", "ppt", "pptx", "xls", "xlsx", "png", "jpg", "jpeg", "tiff"}


@dataclass(frozen=True)
class Detection:
    """Outcome of the detect step."""

    extension: str
    item_type: str  # email | transcript | document
    is_text: bool  # True when bytes are directly decodable as text


def file_extension(filename: str) -> str:
    """Return the lowercase extension of ``filename`` without the dot."""
    _, _, ext = filename.rpartition(".")
    return ext.lower() if ext and ext != filename else ""


def detect(filename: str, content_type: str | None = None) -> Detection:
    """Detect a coarse item type and text-readability from name/content-type."""
    ext = file_extension(filename)

    if ext in _EMAIL_EXTS or (content_type or "").startswith("message/"):
        item_type = "email"
    elif ext in _TRANSCRIPT_EXTS:
        item_type = "transcript"
    else:
        item_type = "document"

    is_text = (
        ext in _TEXT_EXTS
        or (content_type or "").startswith("text/")
        or content_type in {"application/json", "application/xml"}
    )
    # Known binary doc formats are never treated as directly readable text.
    if ext in _DOC_EXTS:
        is_text = False

    return Detection(extension=ext, item_type=item_type, is_text=is_text)
