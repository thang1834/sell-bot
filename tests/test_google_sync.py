"""Google Sheets/Drive sync against a mock transport (no real account)."""

import base64
import json
from urllib.parse import unquote

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from sell_bot.crypto import SecretCipher
from sell_bot.services.errors import InvalidStateError
from sell_bot.services.google_sync import (
    GoogleClient,
    GoogleSyncError,
    GoogleSyncService,
    build_service_account_jwt,
    sync_due_shops,
)
from tests.test_phase1_services import make_shop, make_variant

CIPHER = SecretCipher(base64.b64decode(base64.b64encode(b"k" * 32)))


class MockGoogle:
    def __init__(self, *, fail_status: int | None = None):
        self.calls = []
        self.fail_status = fail_status
        self.files = [
            {"id": f"old-{i}", "name": f"sell-bot-g-shop-2026010{i}T000000Z.json"}
            for i in range(5)
        ]
        self.deleted = []

    async def __call__(self, method, url, headers, json_body=None, raw_body=None):
        self.calls.append((method, url, json_body, raw_body))
        if "oauth2.googleapis.com" in url:
            return 200, {"access_token": "mock-token"}
        if self.fail_status:
            return self.fail_status, {"error": {"message": "permission denied"}}
        if method == "GET" and "/spreadsheets/" in url:
            return 200, {"sheets": [{"properties": {"title": "Sheet1"}}]}
        if method == "GET" and "/drive/v3/files" in url:
            return 200, {"files": self.files}
        if method == "DELETE":
            self.deleted.append(url.rsplit("/", 1)[-1])
            return 204, {}
        if "upload/drive" in url:
            return 200, {"id": "new-file"}
        return 200, {}


async def _setup(session_factory, transport):
    async with session_factory() as session:
        shop, owner = await make_shop(session, slug="g-shop", owner_id=100)
        await make_variant(session, shop, owner, price=50000, stock=["secret-stock-content"])
        client = GoogleClient(transport=transport, access_token="mock-token")
        service = GoogleSyncService(session, shop.id, CIPHER, client)
        await service.configure(
            owner,
            spreadsheet_id="sheet-123",
            drive_folder_id="folder-9",
            sync_enabled=True,
            sync_interval_minutes=60,
            backup_keep=2,
        )
        await session.commit()
        return shop.id, owner


async def test_sheet_sync_creates_tabs_and_never_exports_secrets(session_factory):
    mock = MockGoogle()
    shop_id, owner = await _setup(session_factory, mock)
    async with session_factory() as session:
        client = GoogleClient(transport=mock, access_token="mock-token")
        result = await GoogleSyncService(session, shop_id, CIPHER, client).sync_sheets(owner)
        await session.commit()
    assert result["tabs"] == 4 and result["rows"] > 4
    urls = [url for _m, url, _j, _r in mock.calls]
    assert any(":batchUpdate" in url for url in urls)  # missing tabs created
    payload = json.dumps([j for _m, _u, j, _r in mock.calls if j], ensure_ascii=False)
    assert "secret-stock-content" not in payload
    assert "token" not in payload.lower() or "mock-token" not in payload
    for tab in ("Sản phẩm", "Tồn kho", "Đơn hàng", "Ví-Báo cáo"):
        assert any(tab in unquote(url) for url in urls), tab


async def test_sheet_sync_error_recorded_and_raised(session_factory):
    mock = MockGoogle(fail_status=403)
    shop_id, owner = await _setup(session_factory, MockGoogle())
    async with session_factory() as session:
        client = GoogleClient(transport=mock, access_token="mock-token")
        service = GoogleSyncService(session, shop_id, CIPHER, client)
        with pytest.raises(GoogleSyncError, match="403"):
            await service.sync_sheets(owner)
        await session.commit()
        config = await service.config()
        assert config.last_sync_status == "error"
        assert "403" in config.last_sync_detail


async def test_drive_backup_uploads_and_prunes_keep_n(session_factory):
    mock = MockGoogle()
    shop_id, owner = await _setup(session_factory, mock)
    async with session_factory() as session:
        client = GoogleClient(transport=mock, access_token="mock-token")
        result = await GoogleSyncService(session, shop_id, CIPHER, client).backup_to_drive(
            owner, database_dump=b"fake-dump"
        )
        await session.commit()
    assert result["file"].startswith("sell-bot-g-shop-") and result["file"].endswith(".json")
    uploads = [c for c in mock.calls if "upload/drive" in c[1]]
    assert len(uploads) == 2  # JSON export + DB dump
    assert b"secret-stock-content" not in uploads[0][3]
    assert len(mock.deleted) == 3  # 5 old, keep 2


async def test_sync_due_shops_and_unconfigured(session_factory):
    mock = MockGoogle()
    shop_id, _owner = await _setup(session_factory, mock)
    client = GoogleClient(transport=mock, access_token="mock-token")
    stats = await sync_due_shops(session_factory, CIPHER, client)
    assert stats == {"due": 1, "synced": 1, "failed": 0}
    stats = await sync_due_shops(session_factory, CIPHER, client)
    assert stats["due"] == 0  # interval not elapsed

    async with session_factory() as session:
        service = GoogleSyncService(session, shop_id, CIPHER, GoogleClient())
        config = await service.config()
        config.spreadsheet_id = ""
        await session.flush()
        with pytest.raises(InvalidStateError):
            await service.sync_sheets(_owner)


def test_service_account_jwt_signed():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    jwt = build_service_account_jwt(
        {"client_email": "svc@example.iam.gserviceaccount.com", "private_key": pem},
        now=1_700_000_000,
    )
    header, claims, signature = jwt.split(".")
    assert json.loads(base64.urlsafe_b64decode(header + "=="))["alg"] == "RS256"
    decoded = json.loads(base64.urlsafe_b64decode(claims + "=="))
    assert decoded["iss"] == "svc@example.iam.gserviceaccount.com"
    assert "spreadsheets" in decoded["scope"] and signature
