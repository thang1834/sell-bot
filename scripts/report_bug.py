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
TITLE = "[Bug] Mock GAS lọc số tiền khiến thiếu tiền không vào đối soát thủ công"
BODY = """Scenario test trên VPS 17/12/2026: MockGasEndpoint lọc amount >= số tiền intent nên chuyển
khoản thiếu tiền trả not_found, không tới nhánh manual_review, lệch GAS thật vốn trả matched kèm số
tiền lệch.

Cách sửa (commit 4f36ffa): mock khớp theo mã thanh toán bất kể số tiền, thêm test
test_mock_gas_underpayment_surfaces_as_matched. Scenario thiếu tiền -> đối soát thủ công -> gán đơn
PASS sau sửa, 28/28 scenario đạt.

Issue đóng khi CI xanh; tái phát thì comment tại đây.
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
                    "CI trên main đã xanh sau commit sửa 4f36ffa. "
                    "Đóng issue; tái phát thì mở lại/comment tại đây."
                )
            },
        )
        status, _ = api("PATCH", f"/issues/{existing['number']}", {"state": "closed"})
        print(f"closed bug issue #{existing['number']}: {status}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
