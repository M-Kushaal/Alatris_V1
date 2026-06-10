"""Live: fetch + ingest a Gmail thread into a deal (Phase 4 step 2).

Uses a stored Google connection (from the OAuth step) to pull a thread and ingest
each message through the existing pipeline. Read-only; dedups by Message-ID.

Usage (from apps/api, with the dev env + a stored google connection):
    uv run python scripts/fetch_gmail_thread.py --deal <DEAL_ID> --thread <GMAIL_THREAD_ID>
    uv run python scripts/fetch_gmail_thread.py --deal <DEAL_ID> --msgid "<rfc822-message-id>"
Optionally pin the connection with --email <account@gmail.com> (defaults to the only
active Google connection).
"""

from __future__ import annotations

import argparse
import asyncio
import uuid

from sqlalchemy import select

from alatris.connectors.google import sync
from alatris.core.db import get_sessionmaker
from alatris.models.connection import Connection


async def _run(args: argparse.Namespace) -> int:
    sessionmaker = get_sessionmaker()
    async with sessionmaker() as session:
        query = select(Connection).where(
            Connection.provider == "google", Connection.status == "active"
        )
        if args.email:
            query = query.where(Connection.account_email == args.email)
        connection = (await session.execute(query)).scalars().first()
        if connection is None:
            print("No active Google connection found (run the OAuth flow first).")
            return 1

        deal_id = uuid.UUID(args.deal)
        if args.thread:
            result = await sync.fetch_and_ingest_thread(session, connection, deal_id, args.thread)
        elif args.msgid:
            result = await sync.resolve_and_fetch_thread(session, connection, deal_id, args.msgid)
        else:
            print("Provide --thread <threadId> or --msgid <rfc822-message-id>.")
            return 1
        await session.commit()

    if result is None:
        print("No thread resolved for that message-id.")
        return 1
    print(
        f"Thread {result.thread_id}: ingested={result.ingested} "
        f"skipped={result.skipped} deduped={result.deduped}"
    )
    for item_id in result.item_ids:
        print(f"  item {item_id}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch + ingest a Gmail thread for a deal.")
    parser.add_argument("--deal", required=True, help="deal (entity) id")
    parser.add_argument("--thread", help="Gmail threadId")
    parser.add_argument("--msgid", help="RFC822 Message-ID to resolve to a thread")
    parser.add_argument("--email", help="connection account email (defaults to the only active)")
    return asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
