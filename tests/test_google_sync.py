"""Google Sheets/Drive sync against a mock transport (no real account)."""

import base64
import json
from urllib.parse import parse_qs, unquote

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
        if method == "POST" and url.endswith("/v4/spreadsheets"):
            return 200, {
                "spreadsheetId": "created-sheet-1",
                "spreadsheetUrl": "https://docs.google.com/spreadsheets/d/created-sheet-1",
            }
        if method == "POST" and "/permissions" in url:
            return 200, {"id": "perm-1", "role": json_body.get("role")}
        if method == "POST" and "/drive/v3/files" in url and "upload" not in url:
            return 200, {
                "id": "created-folder-1",
                "name": json_body.get("name"),
                "webViewLink": "https://drive.google.com/drive/folders/created-folder-1",
            }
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


async def test_create_workspace_creates_shares_and_is_idempotent(session_factory):
    mock = MockGoogle()
    async with session_factory() as session:
        shop, owner = await make_shop(session, slug="ws-shop", owner_id=100)
        client = GoogleClient(transport=mock, access_token="mock-token")
        service = GoogleSyncService(session, shop.id, CIPHER, client)
        result = await service.create_workspace(owner, "owner@example.com")
        await session.commit()
        assert result["created"] is True
        assert result["spreadsheet_id"] == "created-sheet-1"
        assert result["drive_folder_id"] == "created-folder-1"
        assert result["shared_with"] == "owner@example.com"
        config = await service.config()
        assert config.spreadsheet_id == "created-sheet-1"
        assert config.drive_folder_id == "created-folder-1"
        assert config.sync_enabled is True
        # Second call: existing ids returned, no new create calls.
        creates_before = len(
            [c for c in mock.calls if c[0] == "POST" and "/permissions" not in c[1]]
        )
        again = await service.create_workspace(owner)
        await session.commit()
        assert again["created"] is False
        assert again["spreadsheet_id"] == "created-sheet-1"
        creates_after = len(
            [c for c in mock.calls if c[0] == "POST" and "/permissions" not in c[1]]
        )
        assert creates_after == creates_before
    sheet_create = [c for c in mock.calls if c[1].endswith("/v4/spreadsheets")]
    assert sheet_create[0][2]["properties"]["title"].startswith("Sell Bot - ")
    folder_create = [c for c in mock.calls if "/drive/v3/files" in c[1] and c[0] == "POST"]
    assert folder_create[0][2]["name"] == "sell-bot-backup-ws-shop"
    assert folder_create[0][2]["mimeType"] == "application/vnd.google-apps.folder"
    shares = [c for c in mock.calls if "/permissions" in c[1]]
    assert len(shares) == 2
    assert all(c[2]["emailAddress"] == "owner@example.com" for c in shares)
    assert all(c[2]["role"] == "writer" for c in shares)


async def test_create_workspace_partial_config_and_force(session_factory):
    mock = MockGoogle()
    shop_id, owner = await _setup(session_factory, MockGoogle())
    async with session_factory() as session:
        client = GoogleClient(transport=mock, access_token="mock-token")
        service = GoogleSyncService(session, shop_id, CIPHER, client)
        # Already configured by _setup: idempotent, nothing created.
        result = await service.create_workspace(owner)
        assert result["created"] is False
        assert result["spreadsheet_id"] == "sheet-123"
        # Force creates fresh sheet + folder and overwrites config.
        forced = await service.create_workspace(owner, force=True)
        await session.commit()
        assert forced["created"] is True
        assert forced["spreadsheet_id"] == "created-sheet-1"
        assert forced["drive_folder_id"] == "created-folder-1"


async def test_create_workspace_api_error_and_bad_email(session_factory):
    async with session_factory() as session:
        shop, owner = await make_shop(session, slug="err-shop", owner_id=100)
        client = GoogleClient(transport=MockGoogle(fail_status=403), access_token="mock-token")
        service = GoogleSyncService(session, shop.id, CIPHER, client)
        with pytest.raises(GoogleSyncError, match="403"):
            await service.create_workspace(owner)
        with pytest.raises(GoogleSyncError, match="email"):
            await service.create_workspace(owner, "not-an-email")


def _rsa_credentials():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    return {"client_email": "svc@example.iam.gserviceaccount.com", "private_key": pem}


async def test_oauth_refresh_token_exchange_preferred_over_service_account():
    mock = MockGoogle()
    client = GoogleClient(
        _rsa_credentials(),
        oauth_client_id="cid",
        oauth_client_secret="csecret",
        oauth_refresh_token="rtoken",
        transport=mock,
    )
    assert client.uses_oauth
    assert await client._token() == "mock-token"
    body = parse_qs(mock.calls[0][3].decode())
    assert body["grant_type"] == ["refresh_token"]
    assert body["client_id"] == ["cid"]
    assert body["refresh_token"] == ["rtoken"]
    assert "assertion" not in body


async def test_partial_oauth_config_falls_back_to_service_account():
    mock = MockGoogle()
    client = GoogleClient(
        _rsa_credentials(),
        oauth_client_id="cid",
        oauth_refresh_token="rtoken",  # secret missing -> not OAuth
        transport=mock,
    )
    assert not client.uses_oauth
    assert await client._token() == "mock-token"
    body = parse_qs(mock.calls[0][3].decode())
    assert body["grant_type"] == ["urn:ietf:params:oauth:grant-type:jwt-bearer"]
    assert body["assertion"]


def test_oauth_setup_script_helpers(tmp_path):
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "google_oauth_setup", Path(__file__).parent.parent / "scripts/google_oauth_setup.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    url = module.build_consent_url("cid")
    query = parse_qs(url.split("?", 1)[1])
    assert query["access_type"] == ["offline"]
    assert query["prompt"] == ["consent"]
    assert "spreadsheets" in query["scope"][0] and "drive.file" in query["scope"][0]
    assert module.extract_code("http://localhost/?code=abc123&scope=x") == "abc123"
    assert module.extract_code("  bare-code ") == "bare-code"

    seen = {}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self):
            return b'{"refresh_token": "rt", "access_token": "at"}'

    def fake_opener(request):
        seen["body"] = parse_qs(request.data.decode())
        return FakeResponse()

    payload = module.exchange_code("cid", "csecret", "abc123", opener=fake_opener)
    assert payload["refresh_token"] == "rt"
    assert seen["body"]["grant_type"] == ["authorization_code"]

    updated = module.update_env_text(
        "A=1\nGOOGLE_OAUTH_CLIENT_ID=old\n",
        module.env_lines("cid", "csecret", "rt"),
    )
    assert "GOOGLE_OAUTH_CLIENT_ID=cid" in updated
    assert "GOOGLE_OAUTH_REFRESH_TOKEN=rt" in updated
    assert "A=1" in updated

    (tmp_path / ".gitignore").write_text(".env\n", encoding="utf-8")
    assert module.env_file_is_gitignored(tmp_path / ".env")
