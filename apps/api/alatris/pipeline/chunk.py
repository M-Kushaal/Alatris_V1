"""Semantic chunking by item type (LLD §5).

Rules:
- Email: strip quoted history, one chunk; split by paragraph only past ~1,200 tokens.
- Transcript: chunk per speaker turn, merging short consecutive turns to 300-800 tokens.
- Term sheet: one chunk per clause / numbered section; clause label into section_path.
  Clause boundaries beat the size target.
- CIM / long docs / research: chunk per heading section (400-900 tokens), heading
  trail in section_path, large sections split on paragraph boundaries.

Token counts are word-count approximations (no tokenizer dependency in Phase 1).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_EMAIL_MAX_TOKENS = 1200
_TRANSCRIPT_MIN_TOKENS = 300
_TRANSCRIPT_MAX_TOKENS = 800
_DOC_MAX_TOKENS = 900

_SPEAKER_RE = re.compile(r"^\s*([A-Z][\w .,'\"()-]{0,48}?):\s")
_NUMBERED_RE = re.compile(r"^\s*(\d+(?:\.\d+)*)[.)]?\s+(\S.*)$")
_QUOTE_PREFIXES = (">", "On ", "From:", "Sent:", "-----Original Message-----")


@dataclass(frozen=True)
class ChunkData:
    """A single chunk ready to persist + embed."""

    index: int
    text: str
    token_count: int
    section_path: str | None


def estimate_tokens(text: str) -> int:
    """Approximate token count as whitespace-delimited word count."""
    return len(text.split())


def _paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


def _strip_quotes(text: str) -> str:
    kept: list[str] = []
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith(_QUOTE_PREFIXES):
            break  # Quoted history typically runs to the end of the message.
        kept.append(line)
    return "\n".join(kept).strip()


def _is_heading(line: str) -> bool:
    line = line.strip()
    if not line:
        return False
    if line.startswith("#"):
        return True
    if _NUMBERED_RE.match(line):
        return True
    # Short, mostly-uppercase title line.
    letters = [c for c in line if c.isalpha()]
    if not letters or len(line.split()) > 8:
        return False
    uppercase_ratio = sum(c.isupper() for c in letters) / len(letters)
    return uppercase_ratio > 0.7


def _heading_label(line: str) -> str:
    line = line.strip().lstrip("#").strip()
    return line


def _sectionize(text: str) -> list[tuple[str | None, str]]:
    """Split text into (heading, body) sections on heading lines."""
    sections: list[tuple[str | None, list[str]]] = []
    current_heading: str | None = None
    current_body: list[str] = []
    for line in text.splitlines():
        if _is_heading(line):
            if current_body or current_heading is not None:
                sections.append((current_heading, current_body))
            current_heading = _heading_label(line)
            current_body = []
        else:
            current_body.append(line)
    if current_body or current_heading is not None:
        sections.append((current_heading, current_body))
    return [(h, "\n".join(b).strip()) for h, b in sections if "\n".join(b).strip() or h]


def _chunk_email(text: str) -> list[str]:
    body = _strip_quotes(text)
    if not body:
        return []
    if estimate_tokens(body) <= _EMAIL_MAX_TOKENS:
        return [body]
    # Oversized: pack paragraphs into <= max-token chunks.
    chunks: list[str] = []
    buf: list[str] = []
    for para in _paragraphs(body):
        candidate = "\n\n".join([*buf, para])
        if buf and estimate_tokens(candidate) > _EMAIL_MAX_TOKENS:
            chunks.append("\n\n".join(buf))
            buf = [para]
        else:
            buf.append(para)
    if buf:
        chunks.append("\n\n".join(buf))
    return chunks


def _chunk_transcript(text: str) -> list[str]:
    # Group lines into speaker turns, then merge short turns into segments.
    turns: list[str] = []
    current: list[str] = []
    for line in text.splitlines():
        if _SPEAKER_RE.match(line) and current:
            turns.append("\n".join(current).strip())
            current = [line]
        else:
            current.append(line)
    if current:
        turns.append("\n".join(current).strip())
    turns = [t for t in turns if t]

    segments: list[str] = []
    buf: list[str] = []
    for turn in turns:
        buf.append(turn)
        if estimate_tokens("\n".join(buf)) >= _TRANSCRIPT_MIN_TOKENS:
            segments.append("\n".join(buf))
            buf = []
    if buf:
        if segments and estimate_tokens("\n".join(buf)) < _TRANSCRIPT_MIN_TOKENS:
            segments[-1] = segments[-1] + "\n" + "\n".join(buf)
        else:
            segments.append("\n".join(buf))
    return segments or ([text.strip()] if text.strip() else [])


def _chunk_sectioned(text: str, *, max_tokens: int, split_oversize: bool) -> list[ChunkData]:
    out: list[ChunkData] = []
    idx = 0
    for heading, body in _sectionize(text):
        if not body:
            continue
        pieces: list[str]
        if split_oversize and estimate_tokens(body) > max_tokens:
            pieces = []
            buf: list[str] = []
            for para in _paragraphs(body):
                if buf and estimate_tokens("\n\n".join([*buf, para])) > max_tokens:
                    pieces.append("\n\n".join(buf))
                    buf = [para]
                else:
                    buf.append(para)
            if buf:
                pieces.append("\n\n".join(buf))
        else:
            pieces = [body]
        for piece in pieces:
            out.append(
                ChunkData(
                    index=idx,
                    text=piece,
                    token_count=estimate_tokens(piece),
                    section_path=heading,
                )
            )
            idx += 1
    return out


def chunk_item(item_type: str, sub_type: str | None, text: str) -> list[ChunkData]:
    """Chunk ``text`` according to the item's type and sub-type."""
    text = text.strip()
    if not text:
        return []

    if item_type == "email":
        pieces = _chunk_email(text)
        return [
            ChunkData(index=i, text=p, token_count=estimate_tokens(p), section_path=None)
            for i, p in enumerate(pieces)
        ]

    if item_type == "transcript":
        pieces = _chunk_transcript(text)
        return [
            ChunkData(index=i, text=p, token_count=estimate_tokens(p), section_path=None)
            for i, p in enumerate(pieces)
        ]

    # Documents. Term sheets keep whole clauses (no size split); other docs split.
    if sub_type == "term_sheet":
        chunks = _chunk_sectioned(text, max_tokens=_DOC_MAX_TOKENS, split_oversize=False)
    else:
        chunks = _chunk_sectioned(text, max_tokens=_DOC_MAX_TOKENS, split_oversize=True)

    # A document with no detectable headings still yields one chunk.
    if not chunks:
        return [ChunkData(index=0, text=text, token_count=estimate_tokens(text), section_path=None)]
    return chunks
