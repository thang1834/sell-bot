#!/usr/bin/env python3
"""Back up PostgreSQL with pg_dump and prune old backups (feature 35).

Usage: DATABASE_URL=postgresql://... python scripts/backup_db.py [backup_dir] [keep]
The encryption master key is NOT part of the backup; store it separately.
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path


def pg_url(database_url: str) -> str:
    return database_url.replace("postgresql+asyncpg://", "postgresql://", 1)


def backup_command(database_url: str, target: Path) -> list[str]:
    return ["pg_dump", "--format=custom", f"--file={target}", pg_url(database_url)]


def prune(backup_dir: Path, keep: int) -> list[Path]:
    files = sorted(backup_dir.glob("sell-bot-*.dump"), reverse=True)
    removed = []
    for old in files[max(keep, 1) :]:
        old.unlink()
        removed.append(old)
    return removed


def main() -> int:
    database_url = os.environ.get("DATABASE_URL", "")
    if not database_url:
        print("DATABASE_URL is required", file=sys.stderr)
        return 1
    backup_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "backups")
    keep = int(sys.argv[2]) if len(sys.argv) > 2 else 14
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = backup_dir / f"sell-bot-{stamp}.dump"
    subprocess.run(backup_command(database_url, target), check=True)
    removed = prune(backup_dir, keep)
    print(f"backup written: {target} ({target.stat().st_size} bytes), pruned {len(removed)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
