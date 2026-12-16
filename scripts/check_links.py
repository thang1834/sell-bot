#!/usr/bin/env python3
"""Fail if any relative Markdown link in the repo points at a missing file."""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LINK = re.compile(r"\[[^\]]*\]\(([^)]+)\)")


def main() -> int:
    checked, broken = 0, []
    for md in sorted(ROOT.rglob("*.md")):
        if ".git" in md.parts:
            continue
        for target in LINK.findall(md.read_text(encoding="utf-8")):
            target = target.split("#")[0].strip()
            if not target or target.startswith(("http://", "https://", "mailto:")):
                continue
            checked += 1
            if not (md.parent / target).resolve().exists():
                broken.append(f"{md.relative_to(ROOT)} -> {target}")
    print(f"Checked {checked} internal links, {len(broken)} broken")
    for item in broken:
        print("BROKEN:", item)
    return 1 if broken else 0


if __name__ == "__main__":
    raise SystemExit(main())
