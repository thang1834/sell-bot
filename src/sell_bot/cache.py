"""Redis helpers: shop-scoped cache and fixed-window rate limiting."""

from __future__ import annotations

import json
import logging
from typing import Any

from redis.asyncio import Redis

logger = logging.getLogger(__name__)


def create_redis(redis_url: str) -> Redis:
    return Redis.from_url(redis_url, decode_responses=True)


class ShopCache:
    """Short-lived cache; keys are always scoped by shop to prevent leakage."""

    def __init__(self, redis: Redis) -> None:
        self._redis = redis

    @staticmethod
    def _key(shop_id: int, name: str) -> str:
        if shop_id <= 0:
            raise ValueError("shop_id must be positive")
        return f"cache:shop:{shop_id}:{name}"

    async def get_json(self, shop_id: int, name: str) -> Any | None:
        raw = await self._redis.get(self._key(shop_id, name))
        return json.loads(raw) if raw is not None else None

    async def set_json(self, shop_id: int, name: str, value: Any, ttl_seconds: int = 60) -> None:
        await self._redis.set(self._key(shop_id, name), json.dumps(value), ex=ttl_seconds)

    async def invalidate(self, shop_id: int, name: str) -> None:
        await self._redis.delete(self._key(shop_id, name))


class RateLimiter:
    """Fixed-window limiter keyed by shop and user."""

    def __init__(self, redis: Redis, limit_per_minute: int = 30) -> None:
        self._redis = redis
        self._limit = limit_per_minute

    async def allow(self, shop_id: int | None, telegram_user_id: int, action: str) -> bool:
        key = f"ratelimit:{shop_id or 0}:{telegram_user_id}:{action}"
        try:
            count = await self._redis.incr(key)
            if count == 1:
                await self._redis.expire(key, 60)
            return count <= self._limit
        except Exception:  # Redis outage must not take the shop offline.
            logger.exception("rate limiter unavailable; allowing request")
            return True
