"""Live: poll a Google connection for new mail and route it (Phase 4 step 3).

First run stores the current ``historyId`` as the baseline (no historical backfill).
Subsequent runs pull new messages via ``users.history.list`` and route each through
scoping (subscribed thread → ingest; participant → policy; else drop).

Usage (from apps/api, with the dev env + a stored google connection):
    uv run python scripts/poll_gmail.py
    uv run python scripts/poll_gmail.py --email dawar.iitb@gmail.com
"""

from __future__ import annotations

import argparse
import asyncio

from sqlalchemy import select

from alatris.connectors.google import poll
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
        connections = (await session.execute(query)).scalars().all()
        if not connections:
            print("No active Google connection found (run the OAuth flow first).")
            return 1
        for connection in connections:
            result = await poll.poll_connection(session, connection)
            if result.baseline:
                print(
                    f"{result.mailbox}: baseline set (historyId={result.new_cursor}); "
                    "send a new mail, then run again."
                )
            else:
                print(
                    f"{result.mailbox}: ingested={result.ingested} suggested={result.suggested} "
                    f"dropped={result.dropped} skipped={result.skipped} "
                    f"resynced={result.resynced} cursor={result.new_cursor}"
                )
        await session.commit()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Poll Google connections for new mail.")
    parser.add_argument("--email", help="connection account email (defaults to all active)")
    return asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
