"""Telegram Mini App backend + public API routes (features 40, 41).

Mini App requests carry Telegram ``initData``; the signature is verified
with HMAC-SHA256 keyed by the shop bot token exactly as Telegram
documents (secret = HMAC_SHA256("WebAppData", bot_token)). Catalog and
ordering reuse the same service layer as the bot handlers, so stock,
wallet, flash sale and loyalty rules cannot diverge.

The Mini App needs a public HTTPS domain in production
(MINI_APP_BASE_URL); locally the routes still work over plain HTTP for
tests, but Telegram will not open them inside the client.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qsl

from aiohttp import web
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from sell_bot.config import Settings
from sell_bot.crypto import SecretCipher
from sell_bot.db.models import Shop, ShopBot
from sell_bot.db.repositories import CustomerRepository
from sell_bot.services.errors import DomainError
from sell_bot.services.growth import GrowthService
from sell_bot.services.orders import OrderService
from sell_bot.services.public_api import PublicApiService, authenticate_api_key
from sell_bot.services.wallet import WalletService
from sell_bot.web.partner_api import register_partner_routes
from sell_bot.web.rate_limit import FixedWindowRateLimiter

STATIC_DIR = Path(__file__).parent / "static"
MAX_INIT_DATA_AGE_SECONDS = 24 * 3600
MAX_INIT_DATA_CLOCK_SKEW_SECONDS = 5 * 60
_MAX_DB_ID = 2**63 - 1
_MAX_QTY = 2**31 - 1


def verify_init_data(init_data: str, bot_token: str, *, now: int | None = None) -> dict | None:
    """Return the Telegram user dict when initData is authentic and fresh."""
    if not init_data or not bot_token:
        return None
    pairs = dict(parse_qsl(init_data, keep_blank_values=True))
    received_hash = pairs.pop("hash", "")
    if not received_hash:
        return None
    data_check = "\n".join(f"{key}={pairs[key]}" for key in sorted(pairs))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, data_check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received_hash):
        return None
    try:
        auth_date = int(pairs.get("auth_date", "0") or 0)
    except ValueError:
        return None
    current = int(time.time()) if now is None else now
    if (
        auth_date <= 0
        or current - auth_date > MAX_INIT_DATA_AGE_SECONDS
        or auth_date - current > MAX_INIT_DATA_CLOCK_SKEW_SECONDS
    ):
        return None
    try:
        user = json.loads(pairs.get("user", "{}"))
    except json.JSONDecodeError:
        return None
    if not isinstance(user, dict):
        return None
    user_id = user.get("id")
    if not isinstance(user_id, int) or isinstance(user_id, bool) or user_id <= 0:
        return None
    return user


def register_web_routes(
    app: web.Application,
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    cipher: SecretCipher,
) -> None:
    limiter = FixedWindowRateLimiter(settings.public_api_rate_limit_per_minute)
    app[web.AppKey("sell_bot_limiter", FixedWindowRateLimiter)] = limiter

    async def index(_request: web.Request) -> web.Response:
        return web.FileResponse(STATIC_DIR / "index.html")

    async def static_file(request: web.Request) -> web.Response:
        name = request.match_info["name"]
        if name not in {"app.js", "style.css"}:
            raise web.HTTPNotFound()
        return web.FileResponse(STATIC_DIR / name)

    async def shop_customer(request: web.Request, shop_id: int):
        """Authenticate initData against the shop bot token; return customer."""
        init_data = request.headers.get("X-Telegram-Init-Data", "")
        async with session_factory() as session:
            shop_bot = await session.scalar(
                select(ShopBot).where(ShopBot.shop_id == shop_id, ShopBot.is_active.is_(True))
            )
            if shop_bot is None:
                return None, None
            token = cipher.decrypt(shop_bot.token_encrypted)
            user = verify_init_data(init_data, token)
            if user is None:
                return None, None
            repo = CustomerRepository(session, shop_id)
            customer, _created = await repo.get_or_create(
                int(user["id"]),
                display_name=" ".join(
                    part
                    for part in [user.get("first_name", ""), user.get("last_name", "")]
                    if isinstance(part, str) and part
                ),
                username=user.get("username") if isinstance(user.get("username"), str) else None,
                default_language=settings.default_language,
            )
            await session.commit()
            return customer.id, customer.language

    def shop_id_of(request: web.Request, body: dict | None = None) -> int | None:
        raw = (body or {}).get("shop_id")
        if raw is None or raw == "":
            raw = request.query.get("shop_id")
        if isinstance(raw, bool):
            return None
        if isinstance(raw, int):
            value = raw
        elif isinstance(raw, str):
            text = raw.strip()
            if not (text.isascii() and text.isdigit() and len(text) <= 19):
                return None
            value = int(text)
        else:
            return None
        return value if 0 < value <= _MAX_DB_ID else None

    async def miniapp_catalog(request: web.Request) -> web.Response:
        shop_id = shop_id_of(request)
        if shop_id is None:
            return web.json_response({"error": "invalid shop_id"}, status=400)
        customer_id, _language = await shop_customer(request, shop_id)
        if customer_id is None:
            return web.json_response({"error": "unauthorized"}, status=401)
        async with session_factory() as session:
            shop = await session.get(Shop, shop_id)
            if shop is None:
                return web.json_response({"error": "shop not found"}, status=404)
            products = await PublicApiService(session, shop_id, cipher).list_products()
            growth = GrowthService(session, shop_id)
            flash = [
                {
                    "variant_id": quote.sale.variant_id,
                    "sale_price_vnd": quote.unit_price_vnd,
                    "remaining_units": quote.remaining_units,
                    "ends_at": quote.ends_at.isoformat(),
                }
                for quote in await growth.list_active_flash_sales()
            ]
            balance = await WalletService(session, shop_id).balance(customer_id)
            loyalty = await growth.loyalty_status(customer_id)
            await session.commit()
        return web.json_response(
            {
                "shop": {"id": shop.id, "name": shop.name, "is_open": shop.is_open},
                "products": products,
                "flash_sales": flash,
                "wallet_balance_vnd": balance,
                "loyalty": {
                    "tier_name": loyalty.tier_name,
                    "discount_percent": loyalty.discount_percent,
                    "total_spent_vnd": loyalty.total_spent_vnd,
                },
            }
        )

    async def miniapp_order(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except Exception:
            return web.json_response({"error": "request body must be JSON"}, status=400)
        if not isinstance(body, dict):
            return web.json_response({"error": "request body must be a JSON object"}, status=400)
        shop_id = shop_id_of(request, body)
        variant_id = body.get("variant_id")
        qty = body.get("qty", 1)
        idempotency_key = body.get("idempotency_key")
        promo_code = body.get("promo_code")
        if shop_id is None:
            return web.json_response({"error": "invalid shop_id"}, status=400)
        if (
            not isinstance(variant_id, int)
            or isinstance(variant_id, bool)
            or not 0 < variant_id <= _MAX_DB_ID
        ):
            return web.json_response({"error": "invalid variant_id"}, status=400)
        if not isinstance(qty, int) or isinstance(qty, bool) or not 0 < qty <= _MAX_QTY:
            return web.json_response({"error": "invalid qty"}, status=400)
        if idempotency_key is not None and (
            not isinstance(idempotency_key, str) or len(idempotency_key) > 150
        ):
            return web.json_response({"error": "invalid idempotency_key"}, status=400)
        if promo_code is not None and not isinstance(promo_code, str):
            return web.json_response({"error": "invalid promo_code"}, status=400)
        customer_id, _language = await shop_customer(request, shop_id)
        if customer_id is None:
            return web.json_response({"error": "unauthorized"}, status=401)
        async with session_factory() as session:
            orders = OrderService(
                session,
                shop_id,
                cipher,
                reservation_ttl_minutes=settings.stock_reservation_ttl_minutes,
                payment_ttl_minutes=settings.payment_intent_ttl_minutes,
            )
            try:
                result = await orders.buy_with_wallet(
                    customer_id,
                    variant_id,
                    qty,
                    idempotency_key=(
                        idempotency_key or f"miniapp:{customer_id}:{secrets.token_hex(8)}"
                    ),
                    promo_code=promo_code or None,
                )
                await session.commit()
            except DomainError as exc:
                await session.rollback()
                return web.json_response({"error": str(exc)}, status=400)
        return web.json_response(
            {
                "order_id": result.order.id,
                "status": result.order.status,
                "total_vnd": result.order.total_vnd,
                "contents": result.contents,
            }
        )

    async def api_auth(request: web.Request, scope: str):
        header = request.headers.get("Authorization", "")
        raw_key = header[7:].strip() if header.lower().startswith("bearer ") else ""
        if not limiter.allow(raw_key or "anonymous"):
            return None, web.json_response({"error": "rate limited"}, status=429)
        async with session_factory() as session:
            key = await authenticate_api_key(session, raw_key, scope)
            await session.commit()
        if key is None:
            return None, web.json_response({"error": "unauthorized"}, status=401)
        return key, None

    async def api_products(request: web.Request) -> web.Response:
        key, error = await api_auth(request, "products:read")
        if error is not None:
            return error
        async with session_factory() as session:
            products = await PublicApiService(session, key.shop_id, cipher).list_products()
        return web.json_response({"shop_id": key.shop_id, "products": products})

    async def api_orders(request: web.Request) -> web.Response:
        key, error = await api_auth(request, "orders:read")
        if error is not None:
            return error
        try:
            limit = int(request.query.get("limit", "50"))
        except ValueError:
            return web.json_response({"error": "limit must be an integer"}, status=400)
        async with session_factory() as session:
            orders = await PublicApiService(session, key.shop_id, cipher).list_orders(limit=limit)
        return web.json_response({"shop_id": key.shop_id, "orders": orders})

    app.router.add_get("/miniapp/", index)
    app.router.add_get("/miniapp/{name}", static_file)
    app.router.add_get("/api/miniapp/catalog", miniapp_catalog)
    app.router.add_post("/api/miniapp/orders", miniapp_order)
    app.router.add_get("/api/v1/products", api_products)
    app.router.add_get("/api/v1/orders", api_orders)
    register_partner_routes(app, settings, session_factory, cipher)
