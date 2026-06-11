"""Live: poll a Microsoft connection for new mail and route it (Phase 4 §2.4).

First run stores the current deltaLink as the baseline (no historical backfill).
Subsequent runs pull new messages via ``messages/delta`` and route each through
scoping (subscribed conversation → ingest; participant → policy; else drop).

Usage (from apps/api, with the dev env + a stored msgraph connection):
    uv run python scripts/poll_msgraph.py
    uv run python scripts/poll_msgraph.py --email user@contoso.com
"""

from __future__ import annotations

import argparse
import asyncio

from sqlalchemy import select

from alatris.connectors.msgraph import poll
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
        connections = (await session.execute(query)).scalars().all()
        if not connections:
            print("No active Microsoft connection found (run the OAuth flow first).")
            return 1
        for connection in connections:
            result = await poll.poll_connection(session, connection)
            if result.baseline:
                print(
                    f"{result.mailbox}: baseline set (deltaLink stored); "
                    "send a new mail, then run again."
                )
            else:
                print(
                    f"{result.mailbox}: ingested={result.ingested} suggested={result.suggested} "
                    f"dropped={result.dropped} skipped={result.skipped} "
                    f"resynced={result.resynced}"
                )
        await session.commit()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Poll Microsoft connections for new mail.")
    parser.add_argument("--email", help="connection account email (defaults to all active)")
    return asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
