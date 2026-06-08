"""Text extraction per format (Phase 1 §3.3).

Real parsers for the common deal formats (eml/msg/pdf/docx/xlsx/txt/vtt). PDFs
with too little extractable text fall back to the gateway ``vision`` route (mock
in dev; a real multimodal model later). Email attachments are returned so the
runner can spawn them as child items.

Note: spec names Docling for pdf/docx; we use light pure-Python parsers
(pypdf/python-docx) — same seam, swappable for Docling later.
"""

from __future__ import annotations

import io
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from alatris.core.gateway import Gateway, get_gateway
from alatris.pipeline.detect import Detection, looks_like_transcript
from alatris.prompts.vision import VISION_SYSTEM

ExtractionMethod = Literal["parser", "vision", "failed"]
_MIN_CHARS_PER_PAGE = 200
# Vision instruction. Real OCR needs the page image passed as multimodal input
# (a follow-up: render pages via pymupdf); mock returns a placeholder string.
_VISION_USER = "Transcribe all text from this scanned document page."


@dataclass(frozen=True)
class Attachment:
    """An email attachment, to become a child item."""

    filename: str
    content_type: str | None
    data: bytes


@dataclass
class Extraction:
    """Outcome of the extract step."""

    text: str
    method: ExtractionMethod
    metadata: dict[str, Any] = field(default_factory=dict)
    item_ts: datetime | None = None
    attachments: list[Attachment] = field(default_factory=list)


def _decode(data: bytes) -> str:
    return data.decode("utf-8", errors="replace").strip()


def _extract_eml(data: bytes) -> Extraction:
    import email
    from email.utils import parsedate_to_datetime

    from bs4 import BeautifulSoup

    msg = email.message_from_bytes(data)
    subject = str(msg.get("Subject", "") or "")
    sender = str(msg.get("From", "") or "")
    to = str(msg.get("To", "") or "")
    cc = str(msg.get("Cc", "") or "")

    item_ts: datetime | None = None
    raw_date = msg.get("Date")
    if raw_date:
        try:
            item_ts = parsedate_to_datetime(raw_date)
        except (TypeError, ValueError):
            item_ts = None

    body_parts: list[str] = []
    html_fallback: str | None = None
    attachments: list[Attachment] = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        disp = str(part.get("Content-Disposition", "") or "")
        ctype = part.get_content_type()
        payload = part.get_payload(decode=True)
        if "attachment" in disp.lower() and payload:
            attachments.append(
                Attachment(
                    filename=part.get_filename() or "attachment",
                    content_type=ctype,
                    data=payload if isinstance(payload, bytes) else bytes(payload),
                )
            )
        elif ctype == "text/plain" and payload:
            body_parts.append(_decode(payload if isinstance(payload, bytes) else bytes(payload)))
        elif ctype == "text/html" and payload and html_fallback is None:
            html_fallback = _decode(payload if isinstance(payload, bytes) else bytes(payload))

    body = "\n\n".join(p for p in body_parts if p).strip()
    if not body and html_fallback:
        body = BeautifulSoup(html_fallback, "html.parser").get_text("\n").strip()

    header_line = f"Subject: {subject}\nFrom: {sender}\nTo: {to}"
    text = f"{header_line}\n\n{body}".strip()
    metadata = {"email": {"subject": subject, "from": sender, "to": to, "cc": cc}}
    return Extraction(
        text=text,
        method="parser",
        metadata=metadata,
        item_ts=item_ts,
        attachments=attachments,
    )


def _extract_msg(data: bytes) -> Extraction:
    import extract_msg

    msg = extract_msg.openMsg(io.BytesIO(data))
    subject = str(getattr(msg, "subject", "") or "")
    sender = str(getattr(msg, "sender", "") or "")
    to = str(getattr(msg, "to", "") or "")
    body = str(getattr(msg, "body", "") or "").strip()
    item_ts = getattr(msg, "date", None)
    if not isinstance(item_ts, datetime):
        item_ts = None
    text = f"Subject: {subject}\nFrom: {sender}\nTo: {to}\n\n{body}".strip()
    return Extraction(
        text=text,
        method="parser",
        metadata={"email": {"subject": subject, "from": sender, "to": to, "cc": ""}},
        item_ts=item_ts,
    )


def _extract_pdf(data: bytes, gateway: Gateway) -> Extraction:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    pages = [(page.extract_text() or "") for page in reader.pages]
    text = "\n\n".join(pages).strip()
    page_count = max(len(pages), 1)
    if len(text) / page_count < _MIN_CHARS_PER_PAGE:
        # Scanned / image PDF: vision fallback (mock in dev, real model in paid).
        vtext = gateway.complete("vision", VISION_SYSTEM, _VISION_USER).strip()
        if vtext:
            return Extraction(text=vtext, method="vision", metadata={"page_count": page_count})
        return Extraction(text="", method="failed", metadata={"page_count": page_count})
    return Extraction(text=text, method="parser", metadata={"page_count": page_count})


def _extract_docx(data: bytes) -> Extraction:
    from docx import Document

    document = Document(io.BytesIO(data))
    text = "\n\n".join(p.text for p in document.paragraphs if p.text.strip()).strip()
    return Extraction(text=text, method="parser")


def _extract_xlsx(data: bytes) -> Extraction:
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    lines: list[str] = []
    for sheet in wb.worksheets:
        lines.append(f"# {sheet.title}")
        for row in sheet.iter_rows(values_only=True):
            cells = [str(c) for c in row if c is not None]
            if cells:
                lines.append("\t".join(cells))
    wb.close()
    return Extraction(text="\n".join(lines).strip(), method="parser")


def _extract_vtt(data: bytes) -> Extraction:
    raw = _decode(data)
    turns: list[dict[str, str]] = []
    text_lines: list[str] = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped == "WEBVTT" or "-->" in stripped or stripped.isdigit():
            continue
        speaker = ""
        content = stripped
        if ":" in stripped:
            head, _, rest = stripped.partition(":")
            if len(head) <= 48:
                speaker, content = head.strip(), rest.strip()
        turns.append({"speaker": speaker, "text": content})
        text_lines.append(f"{speaker}: {content}" if speaker else content)
    return Extraction(
        text="\n".join(text_lines).strip(),
        method="parser",
        metadata={"transcript": {"turns": turns}},
    )


def _extract_txt(data: bytes) -> Extraction:
    raw = _decode(data)
    if not looks_like_transcript(raw):
        return Extraction(text=raw, method="parser")
    # Speaker-labelled transcript: parse "Name: text" turns like a VTT cue.
    turns: list[dict[str, str]] = []
    text_lines: list[str] = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        speaker = ""
        content = stripped
        if ":" in stripped:
            head, _, rest = stripped.partition(":")
            if len(head) <= 48:
                speaker, content = head.strip(), rest.strip()
        turns.append({"speaker": speaker, "text": content})
        text_lines.append(f"{speaker}: {content}" if speaker else content)
    return Extraction(
        text="\n".join(text_lines).strip(),
        method="parser",
        metadata={"transcript": {"turns": turns}},
    )


def extract_text(
    data: bytes,
    detection: Detection,
    *,
    gateway: Gateway | None = None,
) -> Extraction:
    """Extract text + structure from ``data`` according to its detected format."""
    gw = gateway or get_gateway()
    try:
        fmt = detection.format
        if fmt == "eml":
            return _extract_eml(data)
        if fmt == "msg":
            return _extract_msg(data)
        if fmt == "pdf":
            return _extract_pdf(data, gw)
        if fmt == "docx":
            return _extract_docx(data)
        if fmt == "xlsx":
            return _extract_xlsx(data)
        if fmt == "vtt":
            return _extract_vtt(data)
        if fmt == "txt":
            return _extract_txt(data)
        if fmt == "image":
            vtext = gw.complete("vision", VISION_SYSTEM, _VISION_USER).strip()
            return Extraction(text=vtext, method="vision" if vtext else "failed")
    except Exception:
        return Extraction(text="", method="failed")
    return Extraction(text="", method="failed")
