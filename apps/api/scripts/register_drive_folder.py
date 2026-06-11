"""Live: register a Drive folder as a watched deal folder (Phase 4 step 4).

Files added/changed in this folder will be ingested into the deal on the next
``poll_drive`` run. Find the folder id in the Drive URL:
``https://drive.google.com/drive/folders/<FOLDER_ID>``.

Usage (from apps/api, with the dev env + a stored google connection):
    uv run python scripts/register_drive_folder.py --deal <DEAL_ID> --folder <FOLDER_ID>
"""

from __future__ import annotations

import argparse
import asyncio
import uuid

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
        connection = (await session.execute(query)).scalars().first()
        if connection is None:
            print("No active Google connection found (run the OAuth flow first).")
            return 1
        sub = await drive_sync.register_deal_folder(
            session, uuid.UUID(args.deal), args.folder, connection.account_email
        )
        await session.commit()
        print(f"Watching Drive folder {args.folder} for deal {args.deal} (sub {sub.id}).")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Register a watched Drive deal folder.")
    parser.add_argument("--deal", required=True, help="deal (entity) id")
    parser.add_argument("--folder", required=True, help="Drive folder id")
    parser.add_argument("--email", help="connection account email (defaults to the only active)")
    return asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
