"""Live: register a OneDrive folder as a watched deal folder (Phase 4 §2.4).

Files added/changed in this folder will be ingested into the deal on the next
``poll_onedrive`` run. Get the folder's item id from Graph (e.g. via the OneDrive
URL or ``GET /me/drive/root:/<path>``).

Usage (from apps/api, with the dev env + a stored msgraph connection):
    uv run python scripts/register_onedrive_folder.py --deal <DEAL_ID> --folder <ITEM_ID>
"""

from __future__ import annotations

import argparse
import asyncio
import uuid

from sqlalchemy import select

from alatris.connectors.msgraph import drive_sync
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
        sub = await drive_sync.register_deal_folder(
            session, uuid.UUID(args.deal), args.folder, connection.account_email
        )
        await session.commit()
        print(f"Watching OneDrive folder {args.folder} for deal {args.deal} (sub {sub.id}).")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Register a watched OneDrive deal folder.")
    parser.add_argument("--deal", required=True, help="deal (entity) id")
    parser.add_argument("--folder", required=True, help="OneDrive folder item id")
    parser.add_argument("--email", help="connection account email (defaults to the only active)")
    return asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
