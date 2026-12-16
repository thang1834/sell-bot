#!/usr/bin/env python3
"""Export one shop's data as JSON (feature 35).

Usage: DATABASE_URL=... ENCRYPTION_MASTER_KEY=... \
    python scripts/export_shop.py <shop_id> <owner_telegram_id> [out.json] [--with-stock]
Stock contents are excluded unless --with-stock is passed by the shop owner;
bot tokens and GAS secrets are never exported.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import sys

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from sell_bot.crypto import SecretCipher
from sell_bot.security.roles import Actor, Role
from sell_bot.services.reports import ReportService


async def run() -> int:
    if len(sys.argv) < 3:
        print(__doc__, file=sys.stderr)
        return 1
    shop_id = int(sys.argv[1])
    owner_telegram_id = int(sys.argv[2])
    out_path = sys.argv[3] if len(sys.argv) > 3 and not sys.argv[3].startswith("--") else "-"
    with_stock = "--with-stock" in sys.argv
    database_url = os.environ["DATABASE_URL"]
    cipher = SecretCipher(base64.b64decode(os.environ["ENCRYPTION_MASTER_KEY"]))
    engine = create_async_engine(database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    actor = Actor(owner_telegram_id, Role.SHOP_OWNER, shop_id)
    async with factory() as session:
        data = await ReportService(session, shop_id, cipher).export_shop_data(
            actor, include_stock_contents=with_stock
        )
        await session.commit()
    await engine.dispose()
    text = json.dumps(data, ensure_ascii=False, indent=2)
    if out_path == "-":
        print(text)
    else:
        with open(out_path, "w", encoding="utf-8") as handle:
            handle.write(text)
        print(f"exported shop {shop_id} to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(run()))
