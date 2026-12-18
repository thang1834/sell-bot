"""Google Sheets sync + Drive backup per shop (secondary data channel).

PostgreSQL is the source of truth. Sheets/Drive receive operational copies
only: no stock contents, bot tokens or secrets are exported by default, and
nothing is read back as primary data.

Two auth routes. Preferred: OAuth refresh token of the shop's own Google
account (GOOGLE_OAUTH_CLIENT_ID/SECRET/REFRESH_TOKEN) so created/backup
files belong to that account. Fallback: a Google service account whose
JSON key file stays on disk outside git (GOOGLE_SERVICE_ACCOUNT_FILE); a
short-lived JWT is signed with cryptography and exchanged for an access
token. A service account owns no Drive storage (quota 0), so it can sync
sheets/folders shared with it but Drive backup uploads fail with 403.
REST calls go through an injectable transport so tests run against a
mock, never a real account.
"""

from __future__ import annotations

import base64
import json
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from urllib.parse import quote, urlencode

import aiohttp
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from sell_bot.crypto import SecretCipher
from sell_bot.db.models import (
    Category,
    Customer,
    Order,
    OrderItem,
    Partner,
    Product,
    ShopGoogleConfig,
    StockItem,
    Variant,
    Wallet,
)
from sell_bot.security.roles import Actor, Role, record_admin_action
from sell_bot.services.common import aware, get_shop, require_feature, utcnow
from sell_bot.services.errors import InvalidStateError
from sell_bot.services.reports import ReportService

SCOPES = "https://www.googleapis.com/auth/spreadsheets https://www.googleapis.com/auth/drive.file"
SHEETS_BASE = "https://sheets.googleapis.com/v4/spreadsheets"
DRIVE_BASE = "https://www.googleapis.com/drive/v3"
DRIVE_UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
TOKEN_URL = "https://oauth2.googleapis.com/token"

# transport(method, url, headers, json_body, raw_body) -> (status, parsed_json)
Transport = Callable[..., Awaitable[tuple[int, dict]]]


class GoogleSyncError(InvalidStateError):
    code = "google_sync_error"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def build_service_account_jwt(credentials: dict, *, now: int | None = None) -> str:
    """RS256 JWT for the OAuth2 token exchange (no extra dependency)."""
    issued = int(time.time()) if now is None else now
    header = {"alg": "RS256", "typ": "JWT"}
    claims = {
        "iss": credentials["client_email"],
        "scope": SCOPES,
        "aud": TOKEN_URL,
        "iat": issued,
        "exp": issued + 3600,
    }
    signing_input = f"{_b64url(json.dumps(header).encode())}.{_b64url(json.dumps(claims).encode())}"
    key = serialization.load_pem_private_key(credentials["private_key"].encode(), password=None)
    signature = key.sign(signing_input.encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{signing_input}.{_b64url(signature)}"


async def _aiohttp_transport(method, url, headers, json_body=None, raw_body=None):
    timeout = aiohttp.ClientTimeout(total=30)
    async with aiohttp.ClientSession(timeout=timeout) as http:
        async with http.request(
            method, url, headers=headers, json=json_body, data=raw_body
        ) as response:
            try:
                payload = await response.json()
            except Exception:
                payload = {}
            return response.status, payload if isinstance(payload, dict) else {}


class GoogleClient:
    def __init__(
        self,
        credentials: dict | None = None,
        *,
        service_account_file: str = "",
        oauth_client_id: str = "",
        oauth_client_secret: str = "",
        oauth_refresh_token: str = "",
        transport: Transport | None = None,
        access_token: str = "",
    ) -> None:
        self._credentials = credentials
        self._file = service_account_file
        self._oauth_client_id = oauth_client_id
        self._oauth_client_secret = oauth_client_secret
        self._oauth_refresh_token = oauth_refresh_token
        self._transport = transport or _aiohttp_transport
        self._access_token = access_token

    @property
    def uses_oauth(self) -> bool:
        """OAuth wins when fully configured; partial config falls back."""
        return bool(
            self._oauth_client_id
            and self._oauth_client_secret
            and self._oauth_refresh_token
        )

    def _load_credentials(self) -> dict:
        if self._credentials is None:
            if not self._file:
                raise GoogleSyncError(
                    "Google auth is not configured: set GOOGLE_OAUTH_CLIENT_ID/"
                    "SECRET/REFRESH_TOKEN or GOOGLE_SERVICE_ACCOUNT_FILE"
                )
            path = Path(self._file)
            if not path.is_file():
                raise GoogleSyncError(f"service account file not found: {self._file}")
            self._credentials = json.loads(path.read_text(encoding="utf-8"))
        return self._credentials

    async def _token(self) -> str:
        if self._access_token:
            return self._access_token
        if self.uses_oauth:
            body = urlencode(
                {
                    "grant_type": "refresh_token",
                    "client_id": self._oauth_client_id,
                    "client_secret": self._oauth_client_secret,
                    "refresh_token": self._oauth_refresh_token,
                }
            ).encode()
        else:
            credentials = self._load_credentials()
            assertion = build_service_account_jwt(credentials)
            body = urlencode(
                {
                    "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                    "assertion": assertion,
                }
            ).encode()
        status, payload = await self._transport(
            "POST",
            TOKEN_URL,
            {"Content-Type": "application/x-www-form-urlencoded"},
            None,
            body,
        )
        if status != 200 or not payload.get("access_token"):
            raise GoogleSyncError(f"Google token exchange failed (HTTP {status})")
        self._access_token = str(payload["access_token"])
        return self._access_token

    async def _call(self, method, url, json_body=None, raw_body=None, content_type=None):
        token = await self._token()
        headers = {"Authorization": f"Bearer {token}"}
        if content_type:
            headers["Content-Type"] = content_type
        status, payload = await self._transport(method, url, headers, json_body, raw_body)
        if status >= 400:
            detail = ""
            error = payload.get("error")
            if isinstance(error, dict):
                detail = str(error.get("message", ""))[:200]
            raise GoogleSyncError(f"Google API HTTP {status}: {detail or 'request failed'}")
        return payload

    async def ensure_sheet_tabs(self, spreadsheet_id: str, tabs: list[str]) -> None:
        meta = await self._call("GET", f"{SHEETS_BASE}/{spreadsheet_id}")
        existing = {
            sheet.get("properties", {}).get("title")
            for sheet in meta.get("sheets", [])
            if isinstance(sheet, dict)
        }
        missing = [tab for tab in tabs if tab not in existing]
        if missing:
            await self._call(
                "POST",
                f"{SHEETS_BASE}/{spreadsheet_id}:batchUpdate",
                {"requests": [{"addSheet": {"properties": {"title": tab}}} for tab in missing]},
            )

    async def write_tab(self, spreadsheet_id: str, tab: str, rows: list[list]) -> int:
        await self._call(
            "POST",
            f"{SHEETS_BASE}/{spreadsheet_id}/values/{quote(tab)}:clear",
            {},
        )
        await self._call(
            "PUT",
            f"{SHEETS_BASE}/{spreadsheet_id}/values/{quote(tab)}!A1?valueInputOption=RAW",
            {"range": f"{tab}!A1", "majorDimension": "ROWS", "values": rows},
        )
        return len(rows)

    async def drive_upload(self, folder_id: str, name: str, content: bytes, mime_type: str) -> dict:
        boundary = "sellbot-boundary-7f3a"
        metadata = json.dumps({"name": name, "parents": [folder_id] if folder_id else []}).encode()
        body = (
            f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode()
            + metadata
            + f"\r\n--{boundary}\r\nContent-Type: {mime_type}\r\n\r\n".encode()
            + content
            + f"\r\n--{boundary}--".encode()
        )
        return await self._call(
            "POST",
            f"{DRIVE_UPLOAD}?uploadType=multipart",
            raw_body=body,
            content_type=f"multipart/related; boundary={boundary}",
        )

    async def drive_list(self, folder_id: str, name_prefix: str) -> list[dict]:
        query = f"name contains '{name_prefix}' and trashed = false"
        if folder_id:
            query += f" and '{folder_id}' in parents"
        payload = await self._call(
            "GET",
            f"{DRIVE_BASE}/files?q={quote(query)}"
            "&fields=files(id,name,createdTime)&orderBy=createdTime desc&pageSize=100",
        )
        return list(payload.get("files", []))

    async def drive_delete(self, file_id: str) -> None:
        await self._call("DELETE", f"{DRIVE_BASE}/files/{file_id}")

    async def create_spreadsheet(self, title: str) -> dict:
        """Create a spreadsheet owned by the service account."""
        payload = await self._call(
            "POST",
            SHEETS_BASE,
            {"properties": {"title": title}},
        )
        spreadsheet_id = str(payload.get("spreadsheetId") or "")
        if not spreadsheet_id:
            raise GoogleSyncError("Google Sheets create returned no spreadsheetId")
        return {
            "id": spreadsheet_id,
            "url": payload.get("spreadsheetUrl")
            or f"https://docs.google.com/spreadsheets/d/{spreadsheet_id}",
        }

    async def create_drive_folder(self, name: str) -> dict:
        """Create a Drive folder owned by the service account."""
        payload = await self._call(
            "POST",
            f"{DRIVE_BASE}/files?fields=id,name,webViewLink",
            {"name": name, "mimeType": "application/vnd.google-apps.folder"},
        )
        folder_id = str(payload.get("id") or "")
        if not folder_id:
            raise GoogleSyncError("Google Drive folder create returned no id")
        return {
            "id": folder_id,
            "url": payload.get("webViewLink")
            or f"https://drive.google.com/drive/folders/{folder_id}",
        }

    async def share_file(self, file_id: str, email: str, role: str = "writer") -> dict:
        """Share a file/folder the authenticated account owns with one user."""
        if role not in ("reader", "commenter", "writer"):
            raise GoogleSyncError(f"unsupported share role: {role}")
        return await self._call(
            "POST",
            f"{DRIVE_BASE}/files/{file_id}/permissions?sendNotificationEmail=false",
            {"type": "user", "role": role, "emailAddress": email},
        )


def google_client_from_settings(settings) -> GoogleClient:
    """Build a client from platform settings (OAuth preferred)."""
    return GoogleClient(
        service_account_file=settings.google_service_account_file,
        oauth_client_id=settings.google_oauth_client_id,
        oauth_client_secret=settings.google_oauth_client_secret,
        oauth_refresh_token=settings.google_oauth_refresh_token,
    )


class GoogleSyncService:
    TABS = ("Sản phẩm", "Tồn kho", "Đơn hàng", "Ví-Báo cáo")

    def __init__(
        self,
        session: AsyncSession,
        shop_id: int,
        cipher: SecretCipher,
        client: GoogleClient,
    ) -> None:
        self._session = session
        self._shop_id = shop_id
        self._cipher = cipher
        self._client = client

    def _require_owner(self, actor: Actor) -> None:
        if actor.shop_id != self._shop_id and actor.role is not Role.PLATFORM_ADMIN:
            raise InvalidStateError("actor belongs to another shop")
        actor.require(Role.SHOP_OWNER)

    async def config(self) -> ShopGoogleConfig:
        config = await self._session.scalar(
            select(ShopGoogleConfig).where(ShopGoogleConfig.shop_id == self._shop_id)
        )
        if config is None:
            config = ShopGoogleConfig(shop_id=self._shop_id)
            self._session.add(config)
            await self._session.flush()
        return config

    async def configure(
        self,
        actor: Actor,
        *,
        spreadsheet_id: str | None = None,
        drive_folder_id: str | None = None,
        sync_enabled: bool | None = None,
        sync_interval_minutes: int | None = None,
        backup_keep: int | None = None,
    ) -> ShopGoogleConfig:
        self._require_owner(actor)
        config = await self.config()
        if spreadsheet_id is not None:
            config.spreadsheet_id = spreadsheet_id.strip()
        if drive_folder_id is not None:
            config.drive_folder_id = drive_folder_id.strip()
        if sync_enabled is not None:
            config.sync_enabled = sync_enabled
        if sync_interval_minutes is not None:
            if sync_interval_minutes < 0:
                raise InvalidStateError("sync interval cannot be negative")
            config.sync_interval_minutes = sync_interval_minutes
        if backup_keep is not None:
            if backup_keep <= 0:
                raise InvalidStateError("backup_keep must be positive")
            config.backup_keep = backup_keep
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "google_sync_configured",
            target_type="shop",
            target_id=str(self._shop_id),
            detail={
                "spreadsheet_id": config.spreadsheet_id,
                "drive_folder_id": config.drive_folder_id,
                "sync_enabled": config.sync_enabled,
                "sync_interval_minutes": config.sync_interval_minutes,
            },
        )
        return config

    async def create_workspace(
        self, actor: Actor, share_email: str = "", *, force: bool = False
    ) -> dict:
        """Create (once) the shop spreadsheet + Drive backup folder.

        Idempotent: an already-configured shop returns its existing ids
        without creating duplicates, unless ``force`` asks for fresh ones.
        Partial config only creates the missing half. When ``share_email``
        is given both items are shared with the shop owner (writer).
        """
        self._require_owner(actor)
        shop = await get_shop(self._session, self._shop_id)
        await require_feature(self._session, shop, "google_sheets")
        await require_feature(self._session, shop, "google_drive_backup")
        email = share_email.strip()
        if email and "@" not in email:
            raise GoogleSyncError("share email is not a valid email address")
        config = await self.config()
        created_sheet = created_folder = False
        if force or not config.spreadsheet_id:
            sheet = await self._client.create_spreadsheet(f"Sell Bot - {shop.name}")
            config.spreadsheet_id = sheet["id"]
            created_sheet = True
        if force or not config.drive_folder_id:
            folder = await self._client.create_drive_folder(f"sell-bot-backup-{shop.slug}")
            config.drive_folder_id = folder["id"]
            created_folder = True
        config.sync_enabled = True
        await self._session.flush()
        shared = False
        if email:
            await self._client.share_file(config.spreadsheet_id, email)
            await self._client.share_file(config.drive_folder_id, email)
            shared = True
        if created_sheet or created_folder or shared:
            await record_admin_action(
                self._session,
                actor,
                "google_workspace_created",
                target_type="shop",
                target_id=str(self._shop_id),
                detail={
                    "spreadsheet_id": config.spreadsheet_id,
                    "drive_folder_id": config.drive_folder_id,
                    "created_sheet": created_sheet,
                    "created_folder": created_folder,
                    "shared_with": email or None,
                },
            )
        return {
            "spreadsheet_id": config.spreadsheet_id,
            "spreadsheet_url": (
                f"https://docs.google.com/spreadsheets/d/{config.spreadsheet_id}"
            ),
            "drive_folder_id": config.drive_folder_id,
            "drive_folder_url": (
                f"https://drive.google.com/drive/folders/{config.drive_folder_id}"
            ),
            "created": created_sheet or created_folder,
            "created_sheet": created_sheet,
            "created_folder": created_folder,
            "shared_with": email or None,
        }

    async def _tab_rows(self, actor: Actor) -> dict[str, list[list]]:
        products = [["variant_id", "product", "variant", "category", "price_vnd", "visible"]]
        stock = [["variant_id", "product", "variant", "available", "reserved", "sold", "void"]]
        rows = (
            await self._session.execute(
                select(Product, Variant, Category)
                .join(Variant, Variant.product_id == Product.id)
                .join(Category, Category.id == Product.category_id)
                .where(Product.shop_id == self._shop_id, Variant.shop_id == self._shop_id)
                .order_by(Product.sort_order, Variant.sort_order)
            )
        ).all()
        for product, variant, category in rows:
            products.append(
                [
                    variant.id,
                    product.name,
                    variant.label,
                    category.name,
                    variant.price_vnd,
                    str(variant.is_visible),
                ]
            )
            counts = {}
            for status in ("available", "reserved", "sold", "void"):
                counts[status] = int(
                    await self._session.scalar(
                        select(func.count())
                        .select_from(StockItem)
                        .where(
                            StockItem.shop_id == self._shop_id,
                            StockItem.variant_id == variant.id,
                            StockItem.status == status,
                        )
                    )
                    or 0
                )
            stock.append(
                [
                    variant.id,
                    product.name,
                    variant.label,
                    counts["available"],
                    counts["reserved"],
                    counts["sold"],
                    counts["void"],
                ]
            )
        orders = [["order_id", "created_at", "status", "total_vnd", "payment", "items"]]
        order_rows = list(
            (
                await self._session.execute(
                    select(Order)
                    .where(Order.shop_id == self._shop_id)
                    .order_by(Order.id.desc())
                    .limit(1000)
                )
            ).scalars()
        )
        for order in order_rows:
            items = list(
                (
                    await self._session.execute(
                        select(OrderItem).where(
                            OrderItem.shop_id == self._shop_id,
                            OrderItem.order_id == order.id,
                        )
                    )
                ).scalars()
            )
            orders.append(
                [
                    order.id,
                    aware(order.created_at).isoformat() if order.created_at else "",
                    order.status,
                    order.total_vnd,
                    order.payment_method,
                    "; ".join(f"{i.product_name} x{i.qty}" for i in items),
                ]
            )
        report = await ReportService(self._session, self._shop_id, self._cipher).shop_report(
            actor, days=30
        )
        wallet_total = int(
            await self._session.scalar(
                select(func.coalesce(func.sum(Wallet.balance_vnd), 0)).where(
                    Wallet.shop_id == self._shop_id
                )
            )
            or 0
        )
        customers = int(
            await self._session.scalar(
                select(func.count()).select_from(Customer).where(Customer.shop_id == self._shop_id)
            )
            or 0
        )
        partners = int(
            await self._session.scalar(
                select(func.count()).select_from(Partner).where(Partner.shop_id == self._shop_id)
            )
            or 0
        )
        summary = [
            ["metric", "value"],
            ["shop", report["shop_name"]],
            ["revenue_30d_vnd", report["revenue_vnd"]],
            ["orders_paid_30d", report["orders_paid"]],
            ["topup_30d_vnd", report["topup_vnd"]],
            ["wallet_balance_total_vnd", wallet_total],
            ["customers", customers],
            ["partners", partners],
            ["synced_at", utcnow().isoformat()],
        ]
        return {
            "Sản phẩm": products,
            "Tồn kho": stock,
            "Đơn hàng": orders,
            "Ví-Báo cáo": summary,
        }

    async def sync_sheets(self, actor: Actor) -> dict:
        """Sync operational tabs; failure is recorded, never breaks selling."""
        self._require_owner(actor)
        await require_feature(
            self._session, await get_shop(self._session, self._shop_id), "google_sheets"
        )
        config = await self.config()
        if not config.spreadsheet_id:
            raise GoogleSyncError("spreadsheet_id is not configured for this shop")
        try:
            tabs = await self._tab_rows(actor)
            await self._client.ensure_sheet_tabs(config.spreadsheet_id, list(tabs))
            total_rows = 0
            for tab, rows in tabs.items():
                total_rows += await self._client.write_tab(config.spreadsheet_id, tab, rows)
        except Exception as exc:
            config.last_sync_at = utcnow()
            config.last_sync_status = "error"
            config.last_sync_detail = str(exc)[:500]
            await self._session.flush()
            await record_admin_action(
                self._session,
                actor,
                "google_sheet_sync_failed",
                target_type="shop",
                target_id=str(self._shop_id),
                detail={"error": str(exc)[:300]},
            )
            raise
        config.last_sync_at = utcnow()
        config.last_sync_status = "ok"
        config.last_sync_detail = f"{len(tabs)} tabs, {total_rows} rows"
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "google_sheet_synced",
            target_type="shop",
            target_id=str(self._shop_id),
            detail={"tabs": len(tabs), "rows": total_rows},
        )
        return {"tabs": len(tabs), "rows": total_rows}

    async def backup_to_drive(self, actor: Actor, *, database_dump: bytes | None = None) -> dict:
        """Upload shop JSON export (+ optional DB dump); prune to keep N."""
        self._require_owner(actor)
        await require_feature(
            self._session,
            await get_shop(self._session, self._shop_id),
            "google_drive_backup",
        )
        config = await self.config()
        if not config.drive_folder_id:
            raise GoogleSyncError("drive_folder_id is not configured for this shop")
        shop = await get_shop(self._session, self._shop_id)
        stamp = utcnow().strftime("%Y%m%dT%H%M%SZ")
        prefix = f"sell-bot-{shop.slug}-"
        try:
            export = await ReportService(
                self._session, self._shop_id, self._cipher
            ).export_shop_data(actor, include_stock_contents=False)
            name = f"{prefix}{stamp}.json"
            uploaded = await self._client.drive_upload(
                config.drive_folder_id,
                name,
                json.dumps(export, ensure_ascii=False, indent=2).encode(),
                "application/json",
            )
            if database_dump:
                await self._client.drive_upload(
                    config.drive_folder_id,
                    f"{prefix}{stamp}.dump",
                    database_dump,
                    "application/octet-stream",
                )
            files = await self._client.drive_list(config.drive_folder_id, prefix)
            json_files = [f for f in files if str(f.get("name", "")).endswith(".json")]
            pruned = 0
            for old in json_files[max(1, config.backup_keep) :]:
                await self._client.drive_delete(str(old["id"]))
                pruned += 1
        except Exception as exc:
            config.last_backup_at = utcnow()
            config.last_backup_status = "error"
            config.last_backup_detail = str(exc)[:500]
            await self._session.flush()
            raise
        config.last_backup_at = utcnow()
        config.last_backup_status = "ok"
        config.last_backup_detail = name
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "google_drive_backup",
            target_type="shop",
            target_id=str(self._shop_id),
            detail={"file": name, "pruned": pruned, "keep": config.backup_keep},
        )
        return {"file": name, "file_id": uploaded.get("id"), "pruned": pruned}


async def sync_due_shops(
    session_factory,
    cipher: SecretCipher,
    client: GoogleClient,
    *,
    default_interval_minutes: int = 0,
) -> dict[str, int]:
    """Periodic sync for shops whose interval elapsed; errors are recorded."""
    stats = {"due": 0, "synced": 0, "failed": 0}
    async with session_factory() as session:
        configs = list(
            (
                await session.execute(
                    select(ShopGoogleConfig).where(ShopGoogleConfig.sync_enabled.is_(True))
                )
            ).scalars()
        )
        due = []
        now = utcnow()
        for config in configs:
            interval = config.sync_interval_minutes or default_interval_minutes
            if interval <= 0 or not config.spreadsheet_id:
                continue
            if (
                config.last_sync_at is None
                or (now - aware(config.last_sync_at)).total_seconds() >= interval * 60
            ):
                due.append(config.shop_id)
    for shop_id in due:
        stats["due"] += 1
        async with session_factory() as session:
            service = GoogleSyncService(session, shop_id, cipher, client)
            actor = Actor(0, Role.PLATFORM_ADMIN, shop_id)
            try:
                await service.sync_sheets(actor)
                await session.commit()
                stats["synced"] += 1
            except Exception:
                await session.commit()  # keep the recorded error status
                stats["failed"] += 1
    return stats
