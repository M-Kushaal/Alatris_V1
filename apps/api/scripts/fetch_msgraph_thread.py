"""Live: fetch + ingest a Microsoft (Outlook) conversation into a deal (Phase 4 §2.4).

Uses a stored Microsoft connection (from the OAuth step) to pull a conversation and
ingest each message through the existing pipeline. Read-only; dedups by Message-ID.

Usage (from apps/api, with the dev env + a stored msgraph connection):
    uv run python scripts/fetch_msgraph_thread.py --deal <DEAL_ID> --conversation <CONVERSATION_ID>
    uv run python scripts/fetch_msgraph_thread.py --deal <DEAL_ID> --msgid "<rfc822-message-id>"
Optionally pin the connection with --email <account@domain> (defaults to the only
active Microsoft connection).
"""

from __future__ import annotations

import argparse
import asyncio
import uuid

from sqlalchemy import select

from alatris.connectors.msgraph import sync
from alatris.core.db import get_sessionmaker
from alatris.models.connection import Connection


async def _run(args: argparse.Namespace) -> int:
    sessionmaker = get_sessionmaker()
    async with sessionmaker() as session:
        query = select(Connection).where(
            Connection.provider == "msgraph", Connection.status == "active"
        )
        if args.email:
            query = query.where(Connection.account_email == args.email)
        connection = (await session.execute(query)).scalars().first()
        if connection is None:
            print("No active Microsoft connection found (run the OAuth flow first).")
            return 1

        deal_id = uuid.UUID(args.deal)
        if args.conversation:
            result = await sync.fetch_and_ingest_thread(
                session, connection, deal_id, args.conversation
            )
        elif args.msgid:
            result = await sync.resolve_and_fetch_thread(session, connection, deal_id, args.msgid)
        else:
            print("Provide --conversation <conversationId> or --msgid <rfc822-message-id>.")
            return 1
        await session.commit()

    if result is None:
        print("No conversation resolved for that message-id.")
        return 1
    print(
        f"Conversation {result.conversation_id}: ingested={result.ingested} "
        f"skipped={result.skipped} deduped={result.deduped}"
    )
    for item_id in result.item_ids:
        print(f"  item {item_id}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch + ingest a Microsoft conversation.")
    parser.add_argument("--deal", required=True, help="deal (entity) id")
    parser.add_argument("--conversation", help="Graph conversationId")
    parser.add_argument("--msgid", help="RFC822 Message-ID to resolve to a conversation")
    parser.add_argument("--email", help="connection account email (defaults to the only active)")
    return asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
