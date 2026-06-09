"""End-to-end liveness smoke against REAL datastores + REAL models.

Creates a throwaway deal, ingests a sample term sheet through the real pipeline
(extract → chunk → embed → Qdrant), asks a question, prints the streamed answer +
citation metrics, then deletes the deal (no residue). Proves the whole brain is
alive over Neon + Qdrant + the configured LLMs.

Run from apps/api (paid mode + datastores configured in .env):
    INGEST_MODE=inline uv run python scripts/smoke_e2e.py
"""

from __future__ import annotations

import asyncio

from alatris.core.config import get_settings
from alatris.core.db import get_sessionmaker
from alatris.core.gateway import Route, get_gateway
from alatris.pipeline.runner import run_item_pipeline
from alatris.prompts.answer import ANSWER_SYSTEM
from alatris.retrieval.answer import build_answer_prompt, validate_answer
from alatris.retrieval.context import assemble_context
from alatris.retrieval.intent import classify_intent
from alatris.retrieval.rerank import rerank
from alatris.retrieval.retrieve import hybrid_retrieve
from alatris.schemas.deal import DealCreate
from alatris.services import deals as deal_service
from alatris.services import items as item_service
from alatris.services.deal_delete import delete_deal

_SAMPLE = b"""TERM SHEET - Project Atlas

Buyer: Apex Capital Partners
Purchase Price: USD 250,000,000
Exclusivity Period: 45 days
Escrow: 10% of the purchase price, held for 18 months
Governing Law: Delaware
"""

_QUESTION = "What is the purchase price and who is the buyer?"


async def main() -> int:
    settings = get_settings()
    if settings.gateway_mode == "mock":
        print("Refusing to run the e2e smoke in mock mode. Set GATEWAY_MODE=paid.")
        return 1

    sessionmaker = get_sessionmaker()

    # 1. Create a throwaway deal.
    async with sessionmaker() as session:
        deal = await deal_service.create_deal(
            session, DealCreate(codename="E2E Smoke", mandate_type="sell_side")
        )
        await session.commit()
    deal_id = deal.id
    print(f"deal created: {deal_id}")

    try:
        # 2. Ingest a sample term sheet through the real pipeline.
        async with sessionmaker() as session:
            items = await item_service.create_items(
                session,
                deal_id,
                [
                    item_service.UploadedFile(
                        filename="term_sheet.txt", content_type="text/plain", data=_SAMPLE
                    )
                ],
            )
            for item in items:
                await run_item_pipeline(session, str(item.id))
            await session.commit()
        print(f"ingested {len(items)} item(s) through the pipeline")

        # 3. Ask a question and stream a grounded answer from the real model.
        async with sessionmaker() as session:
            intent = classify_intent(_QUESTION)
            chunks = await hybrid_retrieve(session, deal_id, _QUESTION, intent=intent)
            reranked = rerank(_QUESTION, chunks)
            assembly = assemble_context(reranked)
            prompt = build_answer_prompt(_QUESTION, assembly, intent)
            answer = "".join(
                [tok async for tok in get_gateway().stream(Route.ANSWER, ANSWER_SYSTEM, prompt)]
            )
            metrics = validate_answer(answer, {b.chunk_id for b in assembly.blocks})

        print(f"\nchunks retrieved: {len(chunks)}")
        print(f"intent: {intent}")
        print("\n--- ANSWER ---")
        print(answer)
        print("--- END ANSWER ---")
        print(f"\ncitation metrics: {metrics}")

        ok = len(chunks) > 0 and bool(answer.strip())
        print(f"\nRESULT: {'ALIVE' if ok else 'FAILED'}")
        return 0 if ok else 1
    finally:
        # 4. Clean up — leave no residue across any store.
        async with sessionmaker() as session:
            report = await delete_deal(session, deal_id, actor="e2e-smoke")
            await session.commit()
        print(f"cleanup: deleted deal {deal_id} -> {report}")


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
