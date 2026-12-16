#!/usr/bin/env python3
"""Create one GitHub issue per feature in docs/01-product/feature-catalog.md.

Idempotent: existing issue titles are skipped, so re-running never duplicates.
Auth comes from GH_TOKEN (TU_DONG_HOA_PAT secret, or the Actions token).
"""

import json
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

REPO = os.environ.get("GITHUB_REPOSITORY", "thang1834/sell-bot")
TOKEN = os.environ.get("GH_TOKEN", "")
CATALOG = Path(__file__).resolve().parent.parent / "docs/01-product/feature-catalog.md"


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def api(method: str, path: str, payload: dict | None = None):
    req = urllib.request.Request(
        f"https://api.github.com/repos/{REPO}{path}",
        method=method,
        data=json.dumps(payload).encode() if payload is not None else None,
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req) as res:
            return res.status, json.loads(res.read() or b"{}")
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read() or b"{}")


def parse_catalog() -> list[dict]:
    features, phase = [], None
    for line in CATALOG.read_text(encoding="utf-8").splitlines():
        match = re.match(r"## GĐ(\d)", line)
        if match:
            phase = int(match.group(1))
            continue
        row = re.match(r"\| (\d+) \| (.+?) \| (.+?) \| (P\d) \| (.+?) \|", line)
        if row and phase is not None:
            features.append(
                {
                    "number": int(row.group(1)),
                    "title": row.group(2).strip(),
                    "group": row.group(3).strip(),
                    "priority": row.group(4),
                    "description": row.group(5).strip(),
                    "phase": phase,
                }
            )
    return features


def main() -> int:
    if not TOKEN:
        print("GH_TOKEN is empty", file=sys.stderr)
        return 1
    features = parse_catalog()
    print(f"Catalog: {len(features)} features")
    if len(features) != 44:
        print("Expected 44 features, refusing to continue", file=sys.stderr)
        return 1

    labels = {}
    for feature in features:
        labels[f"giai-doan-{feature['phase']}"] = "1d76db"
        labels[f"uu-tien-{feature['priority'].lower()}"] = "d93f0b"
        labels[f"nhom-{slugify(feature['group'])}"] = "0e8a16"
    for name, color in sorted(labels.items()):
        status, _ = api("POST", "/labels", {"name": name, "color": color})
        print(f"label {name}: {status}")

    existing, page = set(), 1
    while True:
        status, issues = api("GET", f"/issues?state=all&per_page=100&page={page}")
        if status != 200 or not issues:
            break
        existing.update(issue["title"] for issue in issues if "pull_request" not in issue)
        page += 1
    print(f"Existing issues: {len(existing)}")

    created = skipped = 0
    for feature in features:
        title = f"{feature['number']} · {feature['title']}"
        if title in existing:
            skipped += 1
            continue
        body = (
            f"{feature['description']}.\n\n"
            f"- Giai đoạn: GĐ{feature['phase']}\n"
            f"- Nhóm: {feature['group']}\n"
            f"- Ưu tiên: {feature['priority']}\n"
            f"- Nguồn: `docs/01-product/feature-catalog.md` tính năng {feature['number']}\n\n"
            "Chỉ đóng khi có kiểm thử tương ứng trong `docs/05-quality-process/test-plan.md` "
            "và tài liệu liên quan đã cập nhật."
        )
        status, result = api(
            "POST",
            "/issues",
            {
                "title": title,
                "body": body,
                "labels": [
                    f"giai-doan-{feature['phase']}",
                    f"uu-tien-{feature['priority'].lower()}",
                    f"nhom-{slugify(feature['group'])}",
                ],
            },
        )
        if status == 201:
            created += 1
            print(f"created #{result['number']}: {title}")
        else:
            print(f"FAILED {status}: {title} {result}", file=sys.stderr)
            return 1
    print(f"Done: created {created}, skipped {skipped}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
