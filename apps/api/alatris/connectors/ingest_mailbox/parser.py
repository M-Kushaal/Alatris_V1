"""Inbound-mail MIME parsing (Phase 4 §2.3).

Provider-agnostic: turns a raw RFC822 message into the identifiers scoping needs
(Message-ID, thread refs, participants, the deal ingest address) plus the body
and attachments, and reports the DKIM/SPF verdicts and envelope sender for the
webhook's security checks. A forwarded single email (no thread references) is
flagged so it ingests as a one-off rather than starting a subscription.
"""

from __future__ import annotations

import email
from dataclasses import dataclass, field
from datetime import datetime
from email.utils import getaddresses, parsedate_to_datetime


@dataclass
class MailAttachment:
    filename: str
    content_type: str | None
    data: bytes


@dataclass
class ParsedMail:
    message_id: str
    in_reply_to: str | None
    references: list[str]
    from_addr: str
    to_addrs: list[str]
    cc_addrs: list[str]
    subject: str
    body: str
    sent_at: datetime | None
    envelope_sender: str
    dkim_pass: bool
    spf_pass: bool
    attachments: list[MailAttachment] = field(default_factory=list)

    @property
    def is_forward(self) -> bool:
        """A forwarded one-off: a Fwd subject with no thread-reference chain."""
        subject = self.subject.lower().lstrip()
        forwarded = subject.startswith(("fwd:", "fw:"))
        return forwarded and not self.references and self.in_reply_to is None

    @property
    def participants(self) -> list[str]:
        """All addresses on the message (from + to + cc), lowercased & unique."""
        seen: list[str] = []
        for addr in [self.from_addr, *self.to_addrs, *self.cc_addrs]:
            low = addr.lower()
            if low and low not in seen:
                seen.append(low)
        return seen


def _addresses(raw: str) -> list[str]:
    return [addr.lower() for _name, addr in getaddresses([raw]) if addr]


def _auth_results(message: email.message.Message) -> tuple[bool, bool]:
    """Extract dkim/spf pass verdicts from Authentication-Results headers."""
    blob = " ".join(str(v) for v in message.get_all("Authentication-Results", [])).lower()
    return ("dkim=pass" in blob, "spf=pass" in blob)


def parse_mail(raw: bytes) -> ParsedMail:
    """Parse raw RFC822 bytes into a :class:`ParsedMail`."""
    message = email.message_from_bytes(raw)

    references_raw = str(message.get("References", "") or "")
    references = [r for r in references_raw.split() if r.strip()]

    sent_at: datetime | None = None
    if message.get("Date"):
        try:
            sent_at = parsedate_to_datetime(message["Date"])
        except (TypeError, ValueError):
            sent_at = None

    body_parts: list[str] = []
    attachments: list[MailAttachment] = []
    for part in message.walk():
        if part.is_multipart():
            continue
        disposition = str(part.get("Content-Disposition", "") or "").lower()
        payload = part.get_payload(decode=True)
        if "attachment" in disposition and payload:
            attachments.append(
                MailAttachment(
                    filename=part.get_filename() or "attachment",
                    content_type=part.get_content_type(),
                    data=payload if isinstance(payload, bytes) else bytes(payload),
                )
            )
        elif part.get_content_type() == "text/plain" and payload:
            raw_text = payload if isinstance(payload, bytes) else bytes(payload)
            body_parts.append(raw_text.decode("utf-8", errors="replace"))

    dkim_pass, spf_pass = _auth_results(message)
    from_addrs = _addresses(str(message.get("From", "") or ""))
    return_path = _addresses(str(message.get("Return-Path", "") or ""))
    envelope = (return_path[0] if return_path else (from_addrs[0] if from_addrs else "")).lower()

    return ParsedMail(
        message_id=str(message.get("Message-ID", "") or "").strip(),
        in_reply_to=(str(message.get("In-Reply-To", "")).strip() or None),
        references=references,
        from_addr=from_addrs[0] if from_addrs else "",
        to_addrs=_addresses(str(message.get("To", "") or "")),
        cc_addrs=_addresses(str(message.get("Cc", "") or "")),
        subject=str(message.get("Subject", "") or ""),
        body="\n\n".join(p for p in body_parts if p).strip(),
        sent_at=sent_at,
        envelope_sender=envelope,
        dkim_pass=dkim_pass,
        spf_pass=spf_pass,
        attachments=attachments,
    )
