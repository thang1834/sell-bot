"""Partner REST API routes (wholesale partners, X-API-Key auth).

Idempotency-Key is mandatory on order creation: replaying the same key
returns the original order without debiting or delivering twice.
"""

from __future__ import annotations

from aiohttp import web
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from sell_bot.config import Settings
from sell_bot.crypto import SecretCipher
from sell_bot.services.errors import (
    DomainError,
    InsufficientBalanceError,
    InvalidStateError,
    NotFoundError,
    OutOfStockError,
)
from sell_bot.services.partner import (
    PartnerService,
    PartnerSuspendedError,
    PartnerValidationError,
    authenticate_partner_key,
)
from sell_bot.web.rate_limit import FixedWindowRateLimiter


def _error(status: int, code: str, message: str) -> web.Response:
    return web.json_response({"success": False, "error": code, "message": message}, status=status)


def _ok(data: object, status: int = 200) -> web.Response:
    return web.json_response({"success": True, "data": data}, status=status)


_MAX_DB_ID = 2**63 - 1
_MAX_QTY = 2**31 - 1


def _valid_id(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and 0 < value <= _MAX_DB_ID


def register_partner_routes(
    app: web.Application,
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
    cipher: SecretCipher,
) -> None:
    limiter = FixedWindowRateLimiter(getattr(settings, "partner_api_rate_limit_per_minute", 60))

    async def auth(request: web.Request):
        raw_key = request.headers.get("X-API-Key", "").strip()
        if not raw_key:
            return None, _error(401, "missing_api_key", "Missing API key")
        if not limiter.allow(raw_key):
            return None, _error(429, "rate_limited", "Rate limit exceeded")
        async with session_factory() as session:
            try:
                result = await authenticate_partner_key(session, raw_key)
            except PartnerSuspendedError:
                await session.rollback()
                return None, _error(403, "account_suspended", "Account suspended")
            await session.commit()
        if result is None:
            return None, _error(401, "invalid_api_key", "Invalid API key")
        return result, None

    def service(session: AsyncSession, shop_id: int) -> PartnerService:
        return PartnerService(session, shop_id, cipher)

    async def products(request: web.Request) -> web.Response:
        result, error = await auth(request)
        if error is not None:
            return error
        async with session_factory() as session:
            data = await service(session, result.partner.shop_id).list_products()
        return _ok(data)

    async def product_detail(request: web.Request) -> web.Response:
        result, error = await auth(request)
        if error is not None:
            return error
        try:
            variant_id = int(request.match_info["id"])
        except ValueError:
            return _error(422, "invalid_product_id", "Invalid productId")
        if not _valid_id(variant_id):
            return _error(422, "invalid_product_id", "Invalid productId")
        async with session_factory() as session:
            try:
                data = await service(session, result.partner.shop_id).get_product(variant_id)
            except NotFoundError:
                return _error(404, "product_not_found", "Product not found")
        return _ok(data)

    async def balance(request: web.Request) -> web.Response:
        result, error = await auth(request)
        if error is not None:
            return error
        async with session_factory() as session:
            amount = await service(session, result.partner.shop_id).balance(result.partner)
            await session.commit()
        return _ok({"balance": amount, "currency": "VND"})

    async def create_order(request: web.Request) -> web.Response:
        result, error = await auth(request)
        if error is not None:
            return error
        idempotency_key = request.headers.get("Idempotency-Key", "").strip()
        if not idempotency_key:
            return _error(422, "missing_idempotency_key", "Idempotency-Key header is required")
        if len(idempotency_key) > 150:
            return _error(
                422, "invalid_idempotency_key", "Idempotency-Key must be at most 150 characters"
            )
        try:
            body = await request.json()
        except Exception:
            return _error(422, "invalid_body", "Request body must be JSON")
        if not isinstance(body, dict):
            return _error(422, "invalid_body", "Request body must be a JSON object")
        product_id = body.get("productId")
        qty = body.get("qty")
        if not _valid_id(product_id):
            return _error(422, "invalid_product_id", "Invalid productId")
        if not isinstance(qty, int) or isinstance(qty, bool) or not 0 < qty <= _MAX_QTY:
            return _error(422, "invalid_qty", "Invalid qty")
        async with session_factory() as session:
            svc = service(session, result.partner.shop_id)
            # Re-load partner inside this session.
            from sell_bot.db.models import Partner

            partner = await session.get(Partner, result.partner.id)
            try:
                checkout = await svc.place_order(
                    partner, product_id, qty, idempotency_key=idempotency_key
                )
                data = await svc.get_order(partner, checkout.order.id)
                await session.commit()
            except NotFoundError:
                await session.rollback()
                return _error(404, "product_not_found", "Product not found")
            except InsufficientBalanceError:
                await session.rollback()
                return _error(402, "insufficient_balance", "Insufficient balance")
            except OutOfStockError:
                await session.rollback()
                return _error(409, "insufficient_stock", "Insufficient stock")
            except PartnerSuspendedError:
                await session.rollback()
                return _error(403, "account_suspended", "Account suspended")
            except PartnerValidationError as exc:
                await session.rollback()
                return _error(422, "validation_error", str(exc))
            except InvalidStateError as exc:
                await session.rollback()
                message = str(exc)
                if "flash" in message.lower():
                    return _error(409, "insufficient_flash_sale_quantity", message)
                return _error(409, "invalid_state", message)
            except DomainError as exc:
                await session.rollback()
                return _error(400, exc.code, str(exc))
        return _ok(data, status=200 if checkout.already_processed else 201)

    async def orders_history(request: web.Request) -> web.Response:
        result, error = await auth(request)
        if error is not None:
            return error
        try:
            page = int(request.query.get("page", "1"))
            per_page = int(request.query.get("perPage", "20"))
        except ValueError:
            return _error(422, "invalid_pagination", "page/perPage must be integers")
        async with session_factory() as session:
            from sell_bot.db.models import Partner

            partner = await session.get(Partner, result.partner.id)
            data = await service(session, result.partner.shop_id).orders_history(
                partner, page=page, per_page=per_page
            )
        return _ok(data)

    async def order_detail(request: web.Request) -> web.Response:
        result, error = await auth(request)
        if error is not None:
            return error
        try:
            order_id = int(request.match_info["orderId"])
        except ValueError:
            return _error(422, "invalid_order_id", "Invalid orderId")
        if not _valid_id(order_id):
            return _error(422, "invalid_order_id", "Invalid orderId")
        async with session_factory() as session:
            from sell_bot.db.models import Partner

            partner = await session.get(Partner, result.partner.id)
            try:
                data = await service(session, result.partner.shop_id).get_order(partner, order_id)
            except NotFoundError:
                return _error(404, "order_not_found", "Order not found")
        return _ok(data)

    app.router.add_get("/api/partner/products", products)
    app.router.add_get("/api/partner/products/{id}", product_detail)
    app.router.add_get("/api/partner/balance", balance)
    app.router.add_post("/api/partner/orders", create_order)
    app.router.add_get("/api/partner/orders-history", orders_history)
    app.router.add_get("/api/partner/orders/{orderId}", order_detail)
