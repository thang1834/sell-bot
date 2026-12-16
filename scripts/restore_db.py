#!/usr/bin/env python3
"""Verify or restore a pg_dump backup (feature 35).

Verify only (default):  python scripts/restore_db.py backups/sell-bot-....dump
Restore (destructive):  RESTORE_CONFIRM=yes DATABASE_URL=... \
    python scripts/restore_db.py backups/sell-bot-....dump --restore
Restore into a scratch database first and check decryption of a stock/token
sample with the backed-up master key before touching production.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def verify_command(dump_file: Path) -> list[str]:
    return ["pg_restore", "--list", str(dump_file)]


def restore_command(database_url: str, dump_file: Path) -> list[str]:
    url = database_url.replace("postgresql+asyncpg://", "postgresql://", 1)
    return ["pg_restore", "--clean", "--if-exists", f"--dbname={url}", str(dump_file)]


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__, file=sys.stderr)
        return 1
    dump_file = Path(sys.argv[1])
    if not dump_file.is_file() or dump_file.stat().st_size == 0:
        print(f"backup file missing or empty: {dump_file}", file=sys.stderr)
        return 1
    listing = subprocess.run(verify_command(dump_file), check=True, capture_output=True, text=True)
    entries = [line for line in listing.stdout.splitlines() if line and not line.startswith(";")]
    print(f"backup verified: {dump_file} ({len(entries)} TOC entries)")
    if "--restore" not in sys.argv:
        return 0
    if os.environ.get("RESTORE_CONFIRM") != "yes":
        print("set RESTORE_CONFIRM=yes to actually restore", file=sys.stderr)
        return 1
    database_url = os.environ.get("DATABASE_URL", "")
    if not database_url:
        print("DATABASE_URL is required for restore", file=sys.stderr)
        return 1
    subprocess.run(restore_command(database_url, dump_file), check=True)
    print("restore finished; run alembic upgrade head and a decryption sample check")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
