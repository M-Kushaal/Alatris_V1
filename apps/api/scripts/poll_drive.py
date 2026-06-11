"""Live: poll Drive changes for watched deal folders + Meet transcripts (step 4).

First run stores the changes baseline. Subsequent runs ingest new/changed files in
registered deal folders and route Meet transcripts (≥2 attendees match a deal →
auto-link, else suggestion).

Usage (from apps/api, with the dev env + a stored google connection):
    uv run python scripts/poll_drive.py
"""

from __future__ import annotations

import argparse
import asyncio

from sqlalchemy import select

from alatris.connectors.google import drive_sync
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
            result = await drive_sync.poll_drive(session, connection)
            if result.baseline:
                print(
                    f"{result.mailbox}: drive baseline set (cursor={result.new_cursor}); "
                    "add/change a file in a watched folder, then run again."
                )
            else:
                print(
                    f"{result.mailbox}: ingested={result.ingested} "
                    f"transcripts_linked={result.transcripts_linked} "
                    f"transcripts_suggested={result.transcripts_suggested} "
                    f"transcripts_unlinked={result.transcripts_unlinked} "
                    f"skipped={result.skipped} ignored={result.ignored} cursor={result.new_cursor}"
                )
        await session.commit()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Poll Drive changes for watched folders.")
    parser.add_argument("--email", help="connection account email (defaults to all active)")
    return asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
