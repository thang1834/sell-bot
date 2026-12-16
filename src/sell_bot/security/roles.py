"""Three-role authorization: platform admin, shop owner/staff, customer.

Roles are resolved server-side from the database and configuration, never
from client-supplied data. ``shop_id`` comes from the bot that received the
update (see bot middleware), not from callback payloads.
"""

from __future__ import annotations

import functools
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from sell_bot.db.models import ShopMemberRole
from sell_bot.db.repositories import (
    AuditLogRepository,
    PlatformRepository,
    ShopMemberRepository,
)


class Role(StrEnum):
    PLATFORM_ADMIN = "platform_admin"
    SHOP_OWNER = "shop_owner"
    SHOP_STAFF = "shop_staff"
    CUSTOMER = "customer"


_ROLE_RANK = {
    Role.CUSTOMER: 0,
    Role.SHOP_STAFF: 1,
    Role.SHOP_OWNER: 2,
    Role.PLATFORM_ADMIN: 3,
}


class PermissionDenied(PermissionError):
    def __init__(self, required: Role, actual: Role) -> None:
        super().__init__(f"requires {required}, actor is {actual}")
        self.required = required
        self.actual = actual


@dataclass(frozen=True)
class Actor:
    telegram_user_id: int
    role: Role
    shop_id: int | None = None

    def has_at_least(self, required: Role) -> bool:
        return _ROLE_RANK[self.role] >= _ROLE_RANK[required]

    def require(self, required: Role) -> None:
        if not self.has_at_least(required):
            raise PermissionDenied(required, self.role)


async def resolve_actor(
    session: AsyncSession,
    telegram_user_id: int,
    shop_id: int | None,
    platform_admin_ids: frozenset[int] = frozenset(),
) -> Actor:
    if telegram_user_id in platform_admin_ids:
        return Actor(telegram_user_id, Role.PLATFORM_ADMIN, shop_id)
    if await PlatformRepository(session).is_platform_admin(telegram_user_id):
        return Actor(telegram_user_id, Role.PLATFORM_ADMIN, shop_id)
    if shop_id is not None:
        member = await ShopMemberRepository(session, shop_id).get_by_telegram_id(telegram_user_id)
        if member is not None:
            role = Role.SHOP_OWNER if member.role == ShopMemberRole.OWNER.value else Role.SHOP_STAFF
            return Actor(telegram_user_id, role, shop_id)
    return Actor(telegram_user_id, Role.CUSTOMER, shop_id)


def require_role(required: Role) -> Callable:
    """Decorator for service functions taking ``actor`` as first argument."""

    def decorator(func: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
        @functools.wraps(func)
        async def wrapper(actor: Actor, *args: Any, **kwargs: Any) -> Any:
            actor.require(required)
            return await func(actor, *args, **kwargs)

        return wrapper

    return decorator


async def record_admin_action(
    session: AsyncSession,
    actor: Actor,
    action: str,
    *,
    target_type: str = "",
    target_id: str = "",
    detail: dict | None = None,
) -> None:
    """Write an audit entry for an administrative action (no secrets in detail)."""
    await AuditLogRepository(session).append(
        actor_telegram_id=actor.telegram_user_id,
        actor_role=actor.role.value,
        action=action,
        shop_id=actor.shop_id,
        target_type=target_type,
        target_id=target_id,
        detail=detail,
    )
