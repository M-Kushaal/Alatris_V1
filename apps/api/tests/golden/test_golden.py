"""Golden-set assertions (Phase 1 §4).

Builds the deterministic synthetic corpus and runs the real, offline pipeline
stages (detect → extract → classify → chunk → structured) against the stored
expectations declared on each :class:`alatris.sampledata.corpus.SampleFile`.
Model-dependent accuracy (the Exit-Gate ≥90% number) is measured separately by
``scripts/eval_classification.py`` against a real model; this suite locks the
deterministic parsing/chunking behaviour so regressions are caught in CI.

DEVIATIONS asserted here (intentional, documented):
- A ``.txt`` transcript is classified as a *document*; only ``.vtt`` auto-routes
  to ``transcript`` (txt speaker-turn parsing is not implemented).
- Term-sheet structured extraction is the deterministic regex parser; the
  ``structured`` gateway route is the seam for a real model.
"""

from __future__ import annotations

import pytest

from alatris.pipeline.chunk import chunk_item
from alatris.pipeline.classify import classify_item
from alatris.pipeline.detect import detect
from alatris.pipeline.extract import extract_text
from alatris.pipeline.structured import extract_term_sheet
from alatris.sampledata.corpus import SampleFile, golden_corpus

CORPUS = golden_corpus()


def test_corpus_covers_required_types() -> None:
    """The golden set must span the formats the Phase 1 spec calls out."""
    formats = {sample.expect.fmt for sample in CORPUS}
    assert {"pdf", "docx", "xlsx", "eml", "vtt", "txt", "unknown"} <= formats
    assert len(CORPUS) >= 12
    # At least one term sheet, one secondary research doc, one failure case.
    assert any(s.expect.sub_type == "term_sheet" for s in CORPUS)
    assert any(s.expect.data_layer == "secondary" for s in CORPUS)
    assert any(not s.expect.supported for s in CORPUS)


@pytest.mark.parametrize("sample", CORPUS, ids=[s.name for s in CORPUS])
def test_golden_file(sample: SampleFile) -> None:
    expect = sample.expect
    detection = detect(sample.name, sample.content_type, sample.data)

    assert detection.supported is expect.supported, sample.name
    if not expect.supported:
        assert detection.format == "unknown"
        return

    assert detection.format == expect.fmt, sample.name
    assert detection.item_type == expect.item_type, sample.name

    extraction = extract_text(sample.data, detection)
    assert extraction.method == expect.method, sample.name
    assert len(extraction.attachments) == expect.attachments, sample.name
    if expect.method == "failed":
        return

    assert extraction.text, sample.name

    classification = classify_item(extraction.text, sample.name, detection)
    assert classification.item_type == expect.item_type, sample.name
    assert classification.sub_type == expect.sub_type, sample.name
    assert classification.data_layer == expect.data_layer, sample.name

    chunks = chunk_item(classification.item_type, classification.sub_type, extraction.text)
    assert len(chunks) >= expect.min_chunks, sample.name

    if expect.term_fields:
        fields = extract_term_sheet(extraction.text)
        missing = [key for key in expect.term_fields if key not in fields]
        assert not missing, f"{sample.name} missing term-sheet fields: {missing}"
        # Sub-0.8 confidence fields must be flagged, never silently dropped.
        for value in fields.values():
            assert isinstance(value["flagged"], bool)
            if float(value["confidence"]) < 0.8:
                assert value["flagged"] is True
