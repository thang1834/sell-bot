"""Public API keys and signed outbound webhooks for shops (feature 41).

API keys are shown once and stored as SHA-256 hashes. Webhook events are
enqueued in the same transaction as the order change, then dispatched with
an HMAC-SHA256 signature and bounded exponential-backoff retries.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from datetime import timedelta

import aiohttp
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sell_bot.crypto import SecretCipher
from sell_bot.db.models import (
    Order,
    OrderItem,
    Product,
    ShopApiKey,
    StockItem,
    Variant,
    WebhookDelivery,
    WebhookEndpoint,
)
from sell_bot.security.roles import Actor, Role, record_admin_action
from sell_bot.services.common import aware, get_shop, require_feature, utcnow
from sell_bot.services.errors import InvalidStateError, NotFoundError

API_SCOPES = ("products:read", "orders:read")
WEBHOOK_EVENTS = ("order.paid", "order.delivered")
MAX_WEBHOOK_ATTEMPTS = 5


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def sign_webhook(secret: str, body: bytes, timestamp: int) -> str:
    signed = str(timestamp).encode() + b"." + body
    return hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()


def verify_webhook(secret: str, body: bytes, timestamp: int, signature: str) -> bool:
    return hmac.compare_digest(sign_webhook(secret, body, timestamp), signature)


async def enqueue_order_event(
    session: AsyncSession, shop_id: int, event_type: str, order: Order
) -> int:
    """Queue one delivery per subscribed endpoint; safe to call twice."""
    endpoints = list(
        (
            await session.execute(
                select(WebhookEndpoint).where(
                    WebhookEndpoint.shop_id == shop_id,
                    WebhookEndpoint.is_active.is_(True),
                )
            )
        ).scalars()
    )
    event_id = f"{event_type}:{order.id}"
    queued = 0
    for endpoint in endpoints:
        if event_type not in (endpoint.events or []):
            continue
        exists = await session.scalar(
            select(WebhookDelivery.id).where(
                WebhookDelivery.shop_id == shop_id,
                WebhookDelivery.endpoint_id == endpoint.id,
                WebhookDelivery.event_id == event_id,
            )
        )
        if exists is not None:
            continue
        session.add(
            WebhookDelivery(
                shop_id=shop_id,
                endpoint_id=endpoint.id,
                event_type=event_type,
                event_id=event_id,
                payload={
                    "event": event_type,
                    "shop_id": shop_id,
                    "order_id": order.id,
                    "customer_id": order.customer_id,
                    "status": order.status,
                    "total_vnd": order.total_vnd,
                    "payment_method": order.payment_method,
                },
                status="pending",
                attempts=0,
                next_attempt_at=utcnow(),
            )
        )
        queued += 1
    await session.flush()
    return queued


class PublicApiService:
    def __init__(self, session: AsyncSession, shop_id: int, cipher: SecretCipher) -> None:
        self._session = session
        self._shop_id = shop_id
        self._cipher = cipher

    def _require_owner(self, actor: Actor) -> None:
        if actor.shop_id != self._shop_id and actor.role is not Role.PLATFORM_ADMIN:
            raise InvalidStateError("actor belongs to another shop")
        actor.require(Role.SHOP_OWNER)

    async def create_api_key(
        self, actor: Actor, name: str, scopes: list[str] | None = None
    ) -> tuple[ShopApiKey, str]:
        self._require_owner(actor)
        await require_feature(
            self._session, await get_shop(self._session, self._shop_id), "public_api"
        )
        chosen = list(scopes or API_SCOPES)
        if not chosen or any(scope not in API_SCOPES for scope in chosen):
            raise InvalidStateError(f"scopes must be within {API_SCOPES}")
        raw_key = "sbk_" + secrets.token_urlsafe(32)
        key = ShopApiKey(
            shop_id=self._shop_id,
            name=name.strip()[:100],
            key_prefix=raw_key[:12],
            key_hash=hash_api_key(raw_key),
            scopes=chosen,
            is_active=True,
        )
        self._session.add(key)
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "api_key_created",
            target_type="api_key",
            target_id=str(key.id),
            detail={"prefix": key.key_prefix, "scopes": chosen},
        )
        return key, raw_key

    async def revoke_api_key(self, actor: Actor, key_id: int) -> ShopApiKey:
        self._require_owner(actor)
        key = await self._session.scalar(
            select(ShopApiKey).where(ShopApiKey.shop_id == self._shop_id, ShopApiKey.id == key_id)
        )
        if key is None:
            raise NotFoundError("api key not found")
        key.is_active = False
        await self._session.flush()
        return key

    async def list_api_keys(self) -> list[ShopApiKey]:
        result = await self._session.execute(
            select(ShopApiKey).where(ShopApiKey.shop_id == self._shop_id).order_by(ShopApiKey.id)
        )
        return list(result.scalars())

    async def create_webhook(
        self, actor: Actor, url: str, events: list[str] | None = None
    ) -> tuple[WebhookEndpoint, str]:
        self._require_owner(actor)
        await require_feature(
            self._session, await get_shop(self._session, self._shop_id), "webhook"
        )
        if not url.startswith("https://"):
            raise InvalidStateError("webhook url must use https")
        chosen = list(events or WEBHOOK_EVENTS)
        if not chosen or any(event not in WEBHOOK_EVENTS for event in chosen):
            raise InvalidStateError(f"events must be within {WEBHOOK_EVENTS}")
        secret = secrets.token_urlsafe(32)
        endpoint = WebhookEndpoint(
            shop_id=self._shop_id,
            url=url,
            secret_encrypted=self._cipher.encrypt(secret),
            events=chosen,
            is_active=True,
        )
        self._session.add(endpoint)
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "webhook_created",
            target_type="webhook",
            target_id=str(endpoint.id),
        )
        return endpoint, secret

    async def list_webhooks(self) -> list[WebhookEndpoint]:
        result = await self._session.execute(
            select(WebhookEndpoint)
            .where(WebhookEndpoint.shop_id == self._shop_id)
            .order_by(WebhookEndpoint.id)
        )
        return list(result.scalars())

    async def disable_webhook(self, actor: Actor, webhook_id: int) -> WebhookEndpoint:
        self._require_owner(actor)
        endpoint = await self._session.scalar(
            select(WebhookEndpoint).where(
                WebhookEndpoint.shop_id == self._shop_id,
                WebhookEndpoint.id == webhook_id,
            )
        )
        if endpoint is None:
            raise NotFoundError("webhook not found")
        endpoint.is_active = False
        await self._session.flush()
        await record_admin_action(
            self._session, actor, "webhook_disabled", target_type="webhook",
            target_id=str(endpoint.id),
        )
        return endpoint

    async def list_products(self) -> list[dict]:
        rows = (
            await self._session.execute(
                select(Product, Variant)
                .join(Variant, Variant.product_id == Product.id)
                .where(
                    Product.shop_id == self._shop_id,
                    Product.is_visible.is_(True),
                    Variant.shop_id == self._shop_id,
                    Variant.is_visible.is_(True),
                )
                .order_by(Product.sort_order, Variant.sort_order)
            )
        ).all()
        products: dict[int, dict] = {}
        for product, variant in rows:
            entry = products.setdefault(
                product.id,
                {
                    "id": product.id,
                    "name": product.name,
                    "description": product.description,
                    "category_id": product.category_id,
                    "variants": [],
                },
            )
            from sqlalchemy import func

            stock = int(
                await self._session.scalar(
                    select(func.count())
                    .select_from(StockItem)
                    .where(
                        StockItem.shop_id == self._shop_id,
                        StockItem.variant_id == variant.id,
                        StockItem.status == "available",
                    )
                )
                or 0
            )
            entry["variants"].append(
                {
                    "id": variant.id,
                    "label": variant.label,
                    "duration_label": variant.duration_label,
                    "warranty_kind": variant.warranty_kind,
                    "delivery_kind": variant.delivery_kind,
                    "price_vnd": variant.price_vnd,
                    "available_stock": None if variant.delivery_kind == "manual" else stock,
                }
            )
        return list(products.values())

    async def list_orders(self, *, limit: int = 50) -> list[dict]:
        orders = list(
            (
                await self._session.execute(
                    select(Order)
                    .where(Order.shop_id == self._shop_id)
                    .order_by(Order.id.desc())
                    .limit(max(1, min(limit, 200)))
                )
            ).scalars()
        )
        result = []
        for order in orders:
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
            result.append(
                {
                    "id": order.id,
                    "customer_id": order.customer_id,
                    "status": order.status,
                    "total_vnd": order.total_vnd,
                    "discount_vnd": order.discount_vnd,
                    "payment_method": order.payment_method,
                    "paid_at": aware(order.paid_at).isoformat() if order.paid_at else None,
                    "items": [
                        {
                            "variant_id": item.variant_id,
                            "product_name": item.product_name,
                            "variant_label": item.variant_label,
                            "qty": item.qty,
                            "unit_price_vnd": item.unit_price_vnd,
                        }
                        for item in items
                    ],
                }
            )
        return result

    async def dispatch_due_webhooks(self, *, transport=None, limit: int = 50) -> dict[str, int]:
        """Send due deliveries; transport(url, body, headers) -> HTTP status."""
        now = utcnow()
        deliveries = list(
            (
                await self._session.execute(
                    select(WebhookDelivery)
                    .where(
                        WebhookDelivery.shop_id == self._shop_id,
                        WebhookDelivery.status == "pending",
                        WebhookDelivery.next_attempt_at <= now,
                    )
                    .order_by(WebhookDelivery.id)
                    .limit(limit)
                )
            ).scalars()
        )
        stats = {"sent": 0, "delivered": 0, "failed": 0, "retry": 0}
        for delivery in deliveries:
            endpoint = await self._session.get(WebhookEndpoint, delivery.endpoint_id)
            if endpoint is None or not endpoint.is_active:
                delivery.status = "failed"
                delivery.last_error = "endpoint inactive"
                stats["failed"] += 1
                continue
            body = json.dumps(delivery.payload, ensure_ascii=False).encode("utf-8")
            timestamp = int(now.timestamp())
            secret = self._cipher.decrypt(endpoint.secret_encrypted)
            headers = {
                "Content-Type": "application/json",
                "X-SellBot-Event": delivery.event_type,
                "X-SellBot-Timestamp": str(timestamp),
                "X-SellBot-Signature": sign_webhook(secret, body, timestamp),
            }
            delivery.attempts += 1
            stats["sent"] += 1
            try:
                if transport is not None:
                    status = await transport(endpoint.url, body, headers)
                else:
                    timeout = aiohttp.ClientTimeout(total=15)
                    async with aiohttp.ClientSession(timeout=timeout) as http:
                        async with http.post(endpoint.url, data=body, headers=headers) as resp:
                            status = resp.status
            except Exception as exc:  # network failure: retry with backoff
                status = 0
                delivery.last_error = type(exc).__name__
            if 200 <= status < 300:
                delivery.status = "delivered"
                delivery.delivered_at = utcnow()
                delivery.last_error = ""
                stats["delivered"] += 1
            elif delivery.attempts >= MAX_WEBHOOK_ATTEMPTS:
                delivery.status = "failed"
                delivery.last_error = delivery.last_error or f"HTTP {status}"
                stats["failed"] += 1
            else:
                backoff = min(3600, 60 * (2 ** (delivery.attempts - 1)))
                delivery.next_attempt_at = utcnow() + timedelta(seconds=backoff)
                delivery.last_error = delivery.last_error or f"HTTP {status}"
                stats["retry"] += 1
        await self._session.flush()
        return stats


async def authenticate_api_key(
    session: AsyncSession, raw_key: str, required_scope: str
) -> ShopApiKey | None:
    if not raw_key:
        return None
    key = await session.scalar(
        select(ShopApiKey).where(
            ShopApiKey.key_hash == hash_api_key(raw_key),
            ShopApiKey.is_active.is_(True),
        )
    )
    if key is None or required_scope not in (key.scopes or []):
        return None
    if key.expires_at is not None and aware(key.expires_at) <= utcnow():
        return None
    key.last_used_at = utcnow()
    await session.flush()
    return key
