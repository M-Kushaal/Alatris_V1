"""Build a deterministic corpus of synthetic deal files.

Produces real ``.pdf``/``.docx``/``.xlsx``/``.eml``/``.vtt``/``.txt`` bytes — the
same formats a banker uploads — so the ingestion pipeline can be tested against
*stored expectations* without committing binaries or ever touching client data.

Every file carries an :class:`Expect` describing what the pipeline *should*
produce (format, item_type, sub_type, data_layer, whether it should fail, the
extraction method, a minimum chunk count, and which term-sheet fields must be
parsed). The golden test asserts the real pipeline output against these.

The same builders, parametrised by an index, generate the larger demo set.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import format_datetime


@dataclass(frozen=True)
class Expect:
    """What the pipeline should produce for a sample file."""

    fmt: str
    item_type: str
    supported: bool = True
    sub_type: str | None = None
    data_layer: str = "primary"
    method: str = "parser"  # parser | vision | failed
    min_chunks: int = 1
    term_fields: tuple[str, ...] = ()
    attachments: int = 0


@dataclass(frozen=True)
class SampleFile:
    """A synthetic upload plus its expected pipeline outcome."""

    name: str
    data: bytes
    content_type: str
    expect: Expect
    note: str = ""


# --- low-level format builders --------------------------------------------


def build_pdf(lines: list[str]) -> bytes:
    """Render text lines to a minimal single-font PDF via fpdf2 (latin-1 only)."""
    from fpdf import FPDF

    pdf = FPDF(format="A4")
    pdf.set_margins(15, 15, 15)
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("helvetica", size=11)
    for line in lines:
        # fpdf2's core fonts are latin-1; keep sample text in that range.
        # new_x="LMARGIN"/new_y="NEXT" resets the cursor so each line gets full width.
        pdf.multi_cell(w=0, h=6, text=line, new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def build_docx(lines: list[str]) -> bytes:
    from docx import Document

    document = Document()
    for line in lines:
        document.add_paragraph(line)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def build_xlsx(rows: list[list[str]]) -> bytes:
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None  # a new workbook always has an active sheet
    sheet.title = "Model"
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def build_eml(
    *,
    subject: str,
    sender: str,
    to: str,
    body: str,
    sent: datetime,
    attachment: tuple[str, bytes] | None = None,
) -> bytes:
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = to
    message["Date"] = format_datetime(sent)
    message.set_content(body)
    if attachment is not None:
        filename, payload = attachment
        message.add_attachment(payload, maintype="text", subtype="plain", filename=filename)
    return message.as_bytes()


def build_vtt(turns: list[tuple[str, str]]) -> bytes:
    lines = ["WEBVTT", ""]
    for index, (speaker, text) in enumerate(turns, start=1):
        start = f"00:{index:02d}:00.000"
        end = f"00:{index:02d}:30.000"
        lines.append(str(index))
        lines.append(f"{start} --> {end}")
        lines.append(f"{speaker}: {text}")
        lines.append("")
    return "\n".join(lines).encode("utf-8")


# --- content templates -----------------------------------------------------

_TS_DELAWARE = "Governing law: the laws of Delaware apply."


def _term_sheet_lines(buyer: str, price: str, *, structure: str, extra: list[str]) -> list[str]:
    return [
        "BINDING TERM SHEET",
        f"Buyer {buyer} offers a purchase price of {price}.",
        f"The transaction is structured as a {structure} purchase.",
        "Consideration: cash and stock.",
        *extra,
        _TS_DELAWARE,
        "This offer is subject to satisfactory completion of due diligence.",
    ]


# field keys the deterministic parser should recover from the templates above.
_TS_FIELDS: tuple[str, ...] = (
    "buyer_name",
    "price",
    "currency",
    "structure",
    "consideration",
    "governing_law",
    "conditions",
)


def _sent(day: int) -> datetime:
    # Fixed clock so the corpus is byte-stable across runs.
    return datetime(2026, 3, day, 9, 30, tzinfo=UTC)


def golden_corpus() -> list[SampleFile]:
    """Return the 13-file golden set (stored-expectations source of truth)."""
    files: list[SampleFile] = []

    # 1-2. Term sheets (PDF) — primary, structured fields extracted.
    files.append(
        SampleFile(
            name="term_sheet_apex.pdf",
            data=build_pdf(
                _term_sheet_lines(
                    "Apex Capital",
                    "$120,000,000",
                    structure="share",
                    extra=[
                        "Escrow: 10% held for 18 months.",
                        "Exclusivity period of 30 days.",
                        "Earn-out of up to $15m over two years.",
                    ],
                )
            ),
            content_type="application/pdf",
            expect=Expect(
                fmt="pdf",
                item_type="document",
                sub_type="term_sheet",
                term_fields=_TS_FIELDS,
            ),
        )
    )
    files.append(
        SampleFile(
            name="term_sheet_zenith.pdf",
            data=build_pdf(
                _term_sheet_lines(
                    "Zenith Group",
                    "$95,000,000",
                    structure="asset",
                    extra=[
                        "Escrow: 12% held for 24 months.",
                        "Exclusivity period of 45 days.",
                    ],
                )
            ),
            content_type="application/pdf",
            expect=Expect(
                fmt="pdf",
                item_type="document",
                sub_type="term_sheet",
                term_fields=_TS_FIELDS,
            ),
        )
    )

    # 3-4. CIM-style documents (DOCX) — primary documents.
    files.append(
        SampleFile(
            name="cim_falcon.docx",
            data=build_docx(
                [
                    "CONFIDENTIAL INFORMATION MEMORANDUM",
                    "Project Falcon",
                    "Falcon Industries is a leading manufacturer of precision components.",
                    "Revenue grew from $40m to $72m over the last three fiscal years.",
                    "Management projects continued double-digit growth.",
                ]
            ),
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            expect=Expect(fmt="docx", item_type="document", sub_type="cim"),
        )
    )
    files.append(
        SampleFile(
            name="strategy_memo.docx",
            data=build_docx(
                [
                    "Strategic Rationale Memo",
                    "The acquisition consolidates our position in the mid-market segment.",
                    "Synergies are estimated across procurement and distribution.",
                    "Integration is expected to complete within twelve months.",
                ]
            ),
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            expect=Expect(fmt="docx", item_type="document"),
        )
    )

    # 5-7. Emails (.eml), one with an attachment that becomes a child item.
    files.append(
        SampleFile(
            name="email_intro.eml",
            data=build_eml(
                subject="Project Falcon — introduction",
                sender="banker@advisory.com",
                to="buyer@apexcapital.com",
                body="Hi team, attaching context shortly. Happy to set up a call this week.",
                sent=_sent(3),
            ),
            content_type="message/rfc822",
            expect=Expect(fmt="eml", item_type="email"),
        )
    )
    files.append(
        SampleFile(
            name="email_with_note.eml",
            data=build_eml(
                subject="Project Falcon — diligence note attached",
                sender="banker@advisory.com",
                to="buyer@apexcapital.com",
                body="Please find the short diligence note attached.",
                sent=_sent(5),
                attachment=(
                    "note.txt",
                    b"Diligence note: revenue concentration is low; top client < 8% of sales.",
                ),
            ),
            content_type="message/rfc822",
            expect=Expect(fmt="eml", item_type="email", attachments=1),
        )
    )
    files.append(
        SampleFile(
            name="email_followup.eml",
            data=build_eml(
                subject="Re: Project Falcon — next steps",
                sender="buyer@apexcapital.com",
                to="banker@advisory.com",
                body="Thanks — our revised indication is $120m, structured as a share purchase.",
                sent=_sent(7),
            ),
            content_type="message/rfc822",
            expect=Expect(fmt="eml", item_type="email"),
        )
    )

    # 8. Transcript (.vtt) — speaker turns.
    files.append(
        SampleFile(
            name="mgmt_call.vtt",
            data=build_vtt(
                [
                    ("Banker", "Welcome everyone, let's start with the financials."),
                    ("CFO", "Revenue last year was 72 million dollars."),
                    ("Buyer", "And how much of that is recurring?"),
                    ("CFO", "Roughly sixty percent is under contract."),
                    ("Banker", "Great, let's move to the management structure."),
                ]
            ),
            content_type="text/vtt",
            expect=Expect(fmt="vtt", item_type="transcript"),
        )
    )

    # 9. Transcript-style .txt. NOTE: only .vtt auto-classifies as transcript;
    #    a .txt is treated as a document (see DEVIATIONS in the golden test).
    files.append(
        SampleFile(
            name="call_notes.txt",
            data=(
                b"Banker: Thanks for joining the diligence call.\n"
                b"CFO: Happy to walk through the numbers.\n"
                b"Buyer: We're focused on margin trajectory.\n"
                b"CFO: Gross margin has been stable around 40 percent.\n"
            ),
            content_type="text/plain",
            expect=Expect(fmt="txt", item_type="document"),
            note="txt transcript parsing is not implemented; treated as a document",
        )
    )

    # 10. Spreadsheet model (.xlsx) — classified by extension hint as 'model'.
    files.append(
        SampleFile(
            name="financial_model.xlsx",
            data=build_xlsx(
                [
                    ["Year", "Revenue", "EBITDA"],
                    ["2024", "60000000", "9000000"],
                    ["2025", "72000000", "12000000"],
                    ["2026E", "85000000", "15000000"],
                ]
            ),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            expect=Expect(fmt="xlsx", item_type="document", sub_type="model"),
        )
    )

    # 11. Scanned-style PDF: too little text per page → vision fallback (mock).
    files.append(
        SampleFile(
            name="scanned_page.pdf",
            data=build_pdf(["Scan."]),
            content_type="application/pdf",
            expect=Expect(fmt="pdf", item_type="document", method="vision"),
            note="low text-per-page triggers the vision fallback route",
        )
    )

    # 12. Secondary research note that CONTRADICTS the primary price (conflict test).
    files.append(
        SampleFile(
            name="research_valuation.docx",
            data=build_docx(
                [
                    "Equity Research Note",
                    "Independent analyst report on Falcon Industries.",
                    "We estimate a fair value of $80,000,000, below the latest"
                    " buyer indication of $120,000,000.",
                ]
            ),
            content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            expect=Expect(
                fmt="docx",
                item_type="document",
                sub_type="research",
                data_layer="secondary",
            ),
        )
    )

    # 13. Corrupt / unknown file → unsupported → failed.
    files.append(
        SampleFile(
            name="corrupt.bin",
            data=bytes([0x00, 0x01, 0x02, 0x03, 0x7F, 0x10, 0x42, 0x99] * 8),
            content_type="application/octet-stream",
            expect=Expect(
                fmt="unknown",
                item_type="document",
                supported=False,
                method="failed",
                min_chunks=0,
            ),
        )
    )

    return files


# --- demo set (scaled to N mixed files) ------------------------------------

_BUYERS = (
    ("Apex Capital", "$120,000,000", "share"),
    ("Zenith Group", "$95,000,000", "asset"),
    ("Meridian Partners", "$140,000,000", "share"),
    ("Northgate Holdings", "$88,000,000", "asset"),
    ("Crestline Equity", "$155,000,000", "share"),
)


def demo_set(count: int = 30) -> list[SampleFile]:
    """Generate ``count`` mixed synthetic files for the manual E2E demo batch."""
    files: list[SampleFile] = []
    builders = ("term_sheet", "cim", "email", "transcript", "model", "research")
    day = 1
    index = 0
    while len(files) < count:
        kind = builders[index % len(builders)]
        buyer, price, structure = _BUYERS[index % len(_BUYERS)]
        day = (day % 27) + 1
        if kind == "term_sheet":
            files.append(
                SampleFile(
                    name=f"term_sheet_{index:02d}.pdf",
                    data=build_pdf(
                        _term_sheet_lines(
                            buyer,
                            price,
                            structure=structure,
                            extra=[
                                f"Escrow: {8 + index % 6}% held for 18 months.",
                                f"Exclusivity period of {30 + index % 30} days.",
                            ],
                        )
                    ),
                    content_type="application/pdf",
                    expect=Expect(
                        fmt="pdf",
                        item_type="document",
                        sub_type="term_sheet",
                        term_fields=_TS_FIELDS,
                    ),
                )
            )
        elif kind == "cim":
            files.append(
                SampleFile(
                    name=f"cim_{index:02d}.docx",
                    data=build_docx(
                        [
                            "CONFIDENTIAL INFORMATION MEMORANDUM",
                            f"Target profile {index}",
                            f"Revenue is approximately {60 + index}m with stable margins.",
                        ]
                    ),
                    content_type=(
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                    ),
                    expect=Expect(fmt="docx", item_type="document", sub_type="cim"),
                )
            )
        elif kind == "email":
            files.append(
                SampleFile(
                    name=f"email_{index:02d}.eml",
                    data=build_eml(
                        subject=f"Deal update {index}",
                        sender="banker@advisory.com",
                        to=f"buyer{index}@example.com",
                        body=f"Update {index}: indication is {price} from {buyer}.",
                        sent=_sent(day),
                    ),
                    content_type="message/rfc822",
                    expect=Expect(fmt="eml", item_type="email"),
                )
            )
        elif kind == "transcript":
            files.append(
                SampleFile(
                    name=f"call_{index:02d}.vtt",
                    data=build_vtt(
                        [
                            ("Banker", f"Session {index}: let's review progress."),
                            ("CFO", f"Revenue is around {60 + index} million."),
                            ("Buyer", "Understood, thank you."),
                        ]
                    ),
                    content_type="text/vtt",
                    expect=Expect(fmt="vtt", item_type="transcript"),
                )
            )
        elif kind == "model":
            files.append(
                SampleFile(
                    name=f"model_{index:02d}.xlsx",
                    data=build_xlsx(
                        [
                            ["Year", "Revenue"],
                            ["2025", str(60_000_000 + index)],
                            ["2026E", str(72_000_000 + index)],
                        ]
                    ),
                    content_type=(
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
                    ),
                    expect=Expect(fmt="xlsx", item_type="document", sub_type="model"),
                )
            )
        else:  # research
            files.append(
                SampleFile(
                    name=f"research_{index:02d}.docx",
                    data=build_docx(
                        [
                            "Equity Research Note",
                            f"Analyst report {index} with an independent valuation view.",
                        ]
                    ),
                    content_type=(
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                    ),
                    expect=Expect(
                        fmt="docx",
                        item_type="document",
                        sub_type="research",
                        data_layer="secondary",
                    ),
                )
            )
        index += 1
    return files


def write_corpus(files: list[SampleFile], dest: str) -> list[str]:
    """Write ``files`` into ``dest`` (created if needed). Returns written paths."""
    import os

    os.makedirs(dest, exist_ok=True)
    written: list[str] = []
    for sample in files:
        path = os.path.join(dest, sample.name)
        with open(path, "wb") as handle:
            handle.write(sample.data)
        written.append(path)
    return written
