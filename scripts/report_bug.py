#!/usr/bin/env python3
"""Create (once) the bug issue for the phase 1 CI import failure.

Idempotent by exact title. Resolution is recorded in the issue body; the
issue is closed by a later run once CI is green (REPORT_BUG_CLOSE=1).
"""

import json
import os
import sys
import urllib.error
import urllib.request

REPO = os.environ.get("GITHUB_REPOSITORY", "thang1834/sell-bot")
TOKEN = os.environ.get("GH_TOKEN", "")
TITLE = "[Bug] CI GĐ1 đỏ: ModuleNotFoundError: No module named 'tests'"
BODY = """CI run https://github.com/thang1834/sell-bot/actions/runs/49797072932
(commit 0524ab2) đỏ ở bước Pytest:

`ModuleNotFoundError: No module named 'tests'` tại `tests/test_phase1_bot_worker.py:12`.
Chạy local xanh vì rootdir khác môi trường CI.

Cách sửa (commit 87495d1): thêm `tests/__init__.py` và cấu hình pytest
`pythonpath = [".", "src"]` trong `pyproject.toml`, kiểm chứng bằng
`env -u PYTHONPATH pytest -q` xanh toàn bộ.

Issue đóng khi CI trên main xanh trở lại; tái phát thì comment vào issue này.
"""


def api(method, path, payload=None):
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


def main() -> int:
    if not TOKEN:
        print("GH_TOKEN is empty", file=sys.stderr)
        return 1
    api("POST", "/labels", {"name": "bug", "color": "d73a4a"})
    status, issues = api("GET", "/issues?state=all&per_page=100&labels=bug")
    existing = next((i for i in issues if i["title"] == TITLE), None) if status == 200 else None
    if existing is None:
        status, existing = api("POST", "/issues", {"title": TITLE, "body": BODY, "labels": ["bug"]})
        print(f"created bug issue #{existing.get('number')}: {status}")
        if status != 201:
            return 1
    else:
        print(f"bug issue exists #{existing['number']} state={existing['state']}")
    if os.environ.get("REPORT_BUG_CLOSE") == "1" and existing["state"] == "open":
        api(
            "POST",
            f"/issues/{existing['number']}/comments",
            {
                "body": (
                    "CI trên main đã xanh trở lại sau commit sửa 87495d1. "
                    "Đóng issue; tái phát thì mở lại/comment tại đây."
                )
            },
        )
        status, _ = api("PATCH", f"/issues/{existing['number']}", {"state": "closed"})
        print(f"closed bug issue #{existing['number']}: {status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
