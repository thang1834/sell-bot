"""Partner admin commands: partners, keys, balance, wholesale tiers."""

from __future__ import annotations

import html

from aiogram import Router
from aiogram.filters import Command

from sell_bot.db.repositories import CustomerRepository
from sell_bot.i18n import translate
from sell_bot.security.roles import resolve_actor
from sell_bot.services.common import format_money
from sell_bot.services.errors import DomainError
from sell_bot.services.partner import PartnerService

router = Router(name="partner")


def _args(message) -> list[str]:
    return (message.text or "").split()[1:]


async def _context(session, message, shop_id, settings):
    customer, _ = await CustomerRepository(session, shop_id).get_or_create(
        message.from_user.id,
        display_name=message.from_user.first_name or "",
        username=message.from_user.username,
    )
    actor = await resolve_actor(session, message.from_user.id, shop_id, settings.platform_admin_ids)
    return actor, customer.language


async def _run(message, shop_id, session_factory, cipher, settings, usage_key, action):
    if shop_id is None or message.from_user is None:
        return
    async with session_factory() as session:
        actor, language = await _context(session, message, shop_id, settings)
        try:
            text = await action(PartnerService(session, shop_id, cipher), actor, language)
            await session.commit()
        except (DomainError, PermissionError, ValueError, IndexError) as exc:
            await session.rollback()
            detail = (
                translate(usage_key, language)
                if isinstance(exc, (ValueError, IndexError))
                else html.escape(str(exc))
            )
            await message.answer(translate("error_generic", language, detail=detail))
            return
    await message.answer(text)


@router.message(Command("admin_partner_add"))
async def admin_partner_add(message, shop_id, session_factory, cipher, settings):
    args = _args(message)

    async def action(svc, actor, language):
        partner = await svc.create_partner(actor, args[0], " ".join(args[1:]))
        return translate("partner_created", language, id=partner.id, code=html.escape(partner.code))

    await _run(
        message, shop_id, session_factory, cipher, settings, "usage_admin_partner_add", action
    )


@router.message(Command("admin_partners"))
async def admin_partners(message, shop_id, session_factory, cipher, settings):
    async def action(svc, actor, language):
        rows = await svc.list_partners()
        if not rows:
            return translate("partner_none", language)
        lines = [translate("partner_list_title", language)]
        for row in rows:
            lines.append(
                translate(
                    "partner_line",
                    language,
                    id=row["id"],
                    code=html.escape(row["code"]),
                    name=html.escape(row["name"]),
                    status=row["status"],
                    balance=format_money(row["balance_vnd"]),
                )
            )
        return "\n".join(lines)

    await _run(message, shop_id, session_factory, cipher, settings, "usage_admin_partners", action)


@router.message(Command("admin_partner_key"))
async def admin_partner_key(message, shop_id, session_factory, cipher, settings):
    args = _args(message)

    async def action(svc, actor, language):
        _key, raw = await svc.create_api_key(actor, int(args[0]), " ".join(args[1:]))
        return translate("partner_key_created", language, key=html.escape(raw))

    await _run(
        message, shop_id, session_factory, cipher, settings, "usage_admin_partner_key", action
    )


@router.message(Command("admin_partner_revoke_key"))
async def admin_partner_revoke_key(message, shop_id, session_factory, cipher, settings):
    args = _args(message)

    async def action(svc, actor, language):
        await svc.revoke_api_key(actor, int(args[0]))
        return translate("partner_key_revoked", language)

    await _run(
        message,
        shop_id,
        session_factory,
        cipher,
        settings,
        "usage_admin_partner_revoke_key",
        action,
    )


@router.message(Command("admin_partner_suspend", "admin_partner_resume"))
async def admin_partner_status(message, shop_id, session_factory, cipher, settings):
    args = _args(message)
    status = "suspended" if "suspend" in (message.text or "") else "active"

    async def action(svc, actor, language):
        partner = await svc.set_partner_status(actor, int(args[0]), status)
        return translate("partner_status_set", language, id=partner.id, status=partner.status)

    await _run(
        message,
        shop_id,
        session_factory,
        cipher,
        settings,
        "usage_admin_partner_status",
        action,
    )


@router.message(Command("admin_partner_adjust"))
async def admin_partner_adjust(message, shop_id, session_factory, cipher, settings):
    args = _args(message)

    async def action(svc, actor, language):
        balance = await svc.adjust_balance(actor, int(args[0]), int(args[1]), " ".join(args[2:]))
        return translate("partner_balance_set", language, balance=format_money(balance))

    await _run(
        message,
        shop_id,
        session_factory,
        cipher,
        settings,
        "usage_admin_partner_adjust",
        action,
    )


@router.message(Command("admin_wholesale"))
async def admin_wholesale(message, shop_id, session_factory, cipher, settings):
    args = _args(message)

    async def action(svc, actor, language):
        tier = await svc.set_wholesale_tier(actor, int(args[0]), int(args[1]), int(args[2]))
        return translate(
            "wholesale_tier_set",
            language,
            variant=tier.variant_id,
            min_qty=tier.min_quantity,
            price=format_money(tier.unit_price_vnd),
        )

    await _run(message, shop_id, session_factory, cipher, settings, "usage_admin_wholesale", action)


@router.message(Command("admin_wholesale_off"))
async def admin_wholesale_off(message, shop_id, session_factory, cipher, settings):
    args = _args(message)

    async def action(svc, actor, language):
        await svc.remove_wholesale_tier(actor, int(args[0]), int(args[1]))
        return translate("wholesale_tier_removed", language)

    await _run(
        message,
        shop_id,
        session_factory,
        cipher,
        settings,
        "usage_admin_wholesale_off",
        action,
    )


@router.message(Command("admin_min_qty"))
async def admin_min_qty(message, shop_id, session_factory, cipher, settings):
    args = _args(message)

    async def action(svc, actor, language):
        variant = await svc.set_min_order_qty(actor, int(args[0]), int(args[1]))
        return translate(
            "min_order_qty_set", language, variant=variant.id, min_qty=variant.min_order_qty
        )

    await _run(message, shop_id, session_factory, cipher, settings, "usage_admin_min_qty", action)
