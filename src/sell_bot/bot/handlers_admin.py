"""Platform plan management + whole-bot admin coverage commands.

Platform admins manage plans/shops; shop owners manage members, customers
and shop configuration. Secrets are never shown: config summaries only say
whether something is configured.
"""

from __future__ import annotations

import html
import json

from aiogram import Router
from aiogram.filters import Command
from sqlalchemy import select

from sell_bot.db.models import ShopGoogleConfig
from sell_bot.i18n import translate
from sell_bot.security.roles import resolve_actor
from sell_bot.services.common import format_datetime_vn, format_money
from sell_bot.services.errors import DomainError
from sell_bot.services.platform import PlatformService
from sell_bot.services.public_api import PublicApiService

router = Router(name="admin")


def _args(message) -> list[str]:
    return (message.text or "").split()[1:]


async def _actor(session, message, shop_id, settings):
    return await resolve_actor(
        session, message.from_user.id, shop_id, settings.platform_admin_ids
    )


def _lang(settings) -> str:
    return settings.default_language


async def _fail(message, settings, exc: Exception) -> None:
    await message.answer(
        translate("error_generic", _lang(settings), detail=html.escape(str(exc)))
    )


# -- Platform: plans ----------------------------------------------------------


@router.message(Command("platform_plans"))
async def platform_plans(message, session_factory, cipher, settings):
    async with session_factory() as session:
        actor = await _actor(session, message, None, settings)
        try:
            plans = await PlatformService(session, cipher).list_all_plans(actor)
        except DomainError as exc:
            await _fail(message, settings, exc)
            return
    lang = _lang(settings)
    lines = [translate("plans_header", lang)]
    for plan in plans:
        lines.append(
            translate(
                "plan_line",
                lang,
                id=plan.id,
                name=html.escape(plan.name),
                price=format_money(plan.price_vnd),
                state=translate("plan_active" if plan.is_active else "plan_inactive", lang),
                limits=html.escape(json.dumps(plan.limits or {}, ensure_ascii=False)),
            )
        )
    if not plans:
        lines.append(translate("empty_list", lang))
    await message.answer("\n".join(lines)[:4000])


@router.message(Command("platform_seed_plans"))
async def platform_seed_plans(message, session_factory, cipher, settings):
    async with session_factory() as session:
        actor = await _actor(session, message, None, settings)
        try:
            plans = await PlatformService(session, cipher).seed_default_plans(actor)
            await session.commit()
        except DomainError as exc:
            await session.rollback()
            await _fail(message, settings, exc)
            return
    await message.answer(translate("plans_seeded", _lang(settings), count=len(plans)))


@router.message(Command("platform_plan_edit"))
async def platform_plan_edit(message, session_factory, cipher, settings):
    """Usage: see usage_platform_plans i18n key."""
    args = _args(message)
    async with session_factory() as session:
        actor = await _actor(session, message, None, settings)
        try:
            if len(args) < 3:
                raise DomainError(translate("usage_platform_plans", _lang(settings)))
            plan_id, field = int(args[0]), args[1]
            service = PlatformService(session, cipher)
            if field == "price":
                plan = await service.update_plan(actor, plan_id, price_vnd=int(args[2]))
            elif field == "active":
                plan = await service.update_plan(
                    actor, plan_id, is_active=args[2].lower() in ("on", "true", "1")
                )
            elif field == "limit" and len(args) >= 4:
                value = None if args[3].lower() == "none" else int(args[3])
                plan = await service.update_plan(
                    actor, plan_id, limit_key=args[2], limit_value=value
                )
            elif field == "feature" and len(args) >= 4:
                plan = await service.update_plan(
                    actor,
                    plan_id,
                    limit_key=f"feature:{args[2]}",
                    limit_value=args[3].lower() in ("on", "true", "1"),
                )
            else:
                raise DomainError(translate("usage_platform_plans", _lang(settings)))
            await session.commit()
        except (DomainError, ValueError) as exc:
            await session.rollback()
            await _fail(message, settings, exc)
            return
    await message.answer(
        translate("plan_updated", _lang(settings), id=plan.id, name=html.escape(plan.name))
    )


@router.message(Command("platform_shops_by_plan"))
async def platform_shops_by_plan(message, session_factory, cipher, settings):
    args = _args(message)
    async with session_factory() as session:
        actor = await _actor(session, message, None, settings)
        try:
            shops = await PlatformService(session, cipher).shops_by_plan(
                actor, int(args[0])
            )
        except (DomainError, ValueError, IndexError) as exc:
            await _fail(message, settings, exc)
            return
    lang = _lang(settings)
    lines = [translate("shops_by_plan_header", lang, plan=args[0], count=len(shops))]
    lines += [
        translate(
            "shop_line", lang, id=s.id, slug=html.escape(s.slug), status=s.status,
            expires=format_datetime_vn(s.plan_expires_at),
        )
        for s in shops
    ]
    await message.answer("\n".join(lines)[:4000])


@router.message(Command("platform_expiring"))
async def platform_expiring(message, session_factory, cipher, settings):
    args = _args(message)
    days = int(args[0]) if args and args[0].isdigit() else 7
    async with session_factory() as session:
        actor = await _actor(session, message, None, settings)
        try:
            shops = await PlatformService(session, cipher).expiring_shops(actor, days)
        except DomainError as exc:
            await _fail(message, settings, exc)
            return
    lang = _lang(settings)
    lines = [translate("expiring_header", lang, days=days, count=len(shops))]
    lines += [
        translate(
            "shop_line", lang, id=s.id, slug=html.escape(s.slug), status=s.status,
            expires=format_datetime_vn(s.plan_expires_at),
        )
        for s in shops
    ]
    await message.answer("\n".join(lines)[:4000])


@router.message(Command("platform_shop_detail"))
async def platform_shop_detail(message, session_factory, cipher, settings):
    args = _args(message)
    async with session_factory() as session:
        actor = await _actor(session, message, None, settings)
        try:
            detail = await PlatformService(session, cipher).shop_detail(
                actor, int(args[0])
            )
        except (DomainError, ValueError, IndexError) as exc:
            await _fail(message, settings, exc)
            return
    lang = _lang(settings)
    shop, plan = detail["shop"], detail["plan"]
    await message.answer(
        translate(
            "shop_detail",
            lang,
            id=shop.id,
            slug=html.escape(shop.slug),
            name=html.escape(shop.name),
            status=shop.status,
            open=shop.is_open,
            plan=html.escape(plan.name) if plan else "-",
            expires=format_datetime_vn(shop.plan_expires_at),
            customers=detail["customers"],
            members=len(detail["members"]),
            bot=f"@{detail['bot_username']}" if detail["bot_username"] else "-",
            payment=translate(
                "configured" if detail["payment_configured"] else "not_configured", lang
            ),
        )
    )


# -- Shop admin: members / customers / config ---------------------------------


@router.message(Command("admin_members"))
async def admin_members(message, shop_id, session_factory, cipher, settings):
    if shop_id is None:
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            members = await PlatformService(session, cipher).list_members(actor, shop_id)
        except DomainError as exc:
            await _fail(message, settings, exc)
            return
    lang = _lang(settings)
    lines = [translate("members_header", lang)]
    lines += [
        translate("member_line", lang, telegram_id=m.telegram_user_id, role=m.role)
        for m in members
    ]
    await message.answer("\n".join(lines)[:4000])


@router.message(Command("admin_member_add"))
async def admin_member_add(message, shop_id, session_factory, cipher, settings):
    if shop_id is None:
        return
    args = _args(message)
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            if not args:
                raise DomainError(translate("usage_admin_members", _lang(settings)))
            member = await PlatformService(session, cipher).add_member(
                actor, shop_id, int(args[0]), args[1] if len(args) > 1 else "staff"
            )
            await session.commit()
        except (DomainError, ValueError) as exc:
            await session.rollback()
            await _fail(message, settings, exc)
            return
    await message.answer(
        translate(
            "member_added", _lang(settings),
            telegram_id=member.telegram_user_id, role=member.role,
        )
    )


@router.message(Command("admin_member_remove"))
async def admin_member_remove(message, shop_id, session_factory, cipher, settings):
    if shop_id is None:
        return
    args = _args(message)
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            if not args:
                raise DomainError(translate("usage_admin_members", _lang(settings)))
            await PlatformService(session, cipher).remove_member(
                actor, shop_id, int(args[0])
            )
            await session.commit()
        except (DomainError, ValueError) as exc:
            await session.rollback()
            await _fail(message, settings, exc)
            return
    await message.answer(
        translate("member_removed", _lang(settings), telegram_id=args[0])
    )


@router.message(Command("admin_customers"))
async def admin_customers(message, shop_id, session_factory, cipher, settings):
    if shop_id is None:
        return
    args = _args(message)
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            customers = await PlatformService(session, cipher).list_customers(
                actor, shop_id, " ".join(args)
            )
        except DomainError as exc:
            await _fail(message, settings, exc)
            return
    lang = _lang(settings)
    lines = [translate("customers_header", lang)]
    lines += [
        translate(
            "customer_line",
            lang,
            id=c.id,
            name=html.escape(c.display_name or "-"),
            username=html.escape(c.username or "-"),
            language=c.language,
            blocked=translate("customer_blocked_suffix", lang) if c.is_blocked else "",
        )
        for c in customers
    ]
    if not customers:
        lines.append(translate("empty_list", lang))
    await message.answer("\n".join(lines)[:4000])


@router.message(Command("admin_shop_config"))
async def admin_shop_config(message, shop_id, session_factory, cipher, settings):
    if shop_id is None:
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            service = PlatformService(session, cipher)
            await service.list_members(actor, shop_id)
            from sell_bot.db.models import ShopBot, ShopPaymentConfig

            bot = await session.scalar(select(ShopBot).where(ShopBot.shop_id == shop_id))
            payment = await session.scalar(
                select(ShopPaymentConfig).where(ShopPaymentConfig.shop_id == shop_id)
            )
            detail = {
                "bot_username": bot.username if bot else None,
                "payment_configured": bool(payment and payment.is_active),
                "bank_code": payment.bank_code if payment else None,
                "account_no": payment.account_no if payment else None,
            }
            google = await session.scalar(
                select(ShopGoogleConfig).where(ShopGoogleConfig.shop_id == shop_id)
            )
            public_api = PublicApiService(session, shop_id, cipher)
            api_keys = await public_api.list_api_keys()
            webhooks = await public_api.list_webhooks()
        except DomainError as exc:
            await _fail(message, settings, exc)
            return
    lang = _lang(settings)
    await message.answer(
        translate(
            "shop_config_summary",
            lang,
            id=shop_id,
            bot=f"@{detail['bot_username']}" if detail["bot_username"] else "-",
            payment=translate(
                "configured" if detail["payment_configured"] else "not_configured", lang
            ),
            bank=detail["bank_code"] or "-",
            account=detail["account_no"] or "-",
            google=translate(
                "configured"
                if google and (google.spreadsheet_id or google.drive_folder_id)
                else "not_configured",
                lang,
            ),
            api_keys=sum(1 for k in api_keys if k.is_active),
            webhooks=sum(1 for w in webhooks if w.is_active),
        )
    )



@router.message(Command("admin_api_keys"))
async def admin_api_keys(message, shop_id, session_factory, cipher, settings):
    if shop_id is None:
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            await PlatformService(session, cipher).list_members(actor, shop_id)
            keys = await PublicApiService(session, shop_id, cipher).list_api_keys()
        except DomainError as exc:
            await _fail(message, settings, exc)
            return
    lang = _lang(settings)
    lines = [translate("api_keys_header", lang)]
    lines += [
        translate(
            "api_key_line", lang, id=k.id, name=html.escape(k.name),
            prefix=html.escape(k.key_prefix),
            state=translate("plan_active" if k.is_active else "plan_inactive", lang),
        )
        for k in keys
    ]
    if not keys:
        lines.append(translate("empty_list", lang))
    await message.answer("\n".join(lines)[:4000])


@router.message(Command("admin_api_key_revoke"))
async def admin_api_key_revoke(message, shop_id, session_factory, cipher, settings):
    if shop_id is None:
        return
    args = _args(message)
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            key = await PublicApiService(session, shop_id, cipher).revoke_api_key(
                actor, int(args[0])
            )
            await session.commit()
        except (DomainError, ValueError, IndexError) as exc:
            await session.rollback()
            await _fail(message, settings, exc)
            return
    await message.answer(translate("api_key_revoked", _lang(settings), id=key.id))


@router.message(Command("admin_webhooks"))
async def admin_webhooks(message, shop_id, session_factory, cipher, settings):
    if shop_id is None:
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            await PlatformService(session, cipher).list_members(actor, shop_id)
            hooks = await PublicApiService(session, shop_id, cipher).list_webhooks()
        except DomainError as exc:
            await _fail(message, settings, exc)
            return
    lang = _lang(settings)
    lines = [translate("webhooks_header", lang)]
    lines += [
        translate(
            "webhook_line", lang, id=w.id, url=html.escape(w.url),
            state=translate("plan_active" if w.is_active else "plan_inactive", lang),
        )
        for w in hooks
    ]
    if not hooks:
        lines.append(translate("empty_list", lang))
    await message.answer("\n".join(lines)[:4000])


@router.message(Command("admin_webhook_off"))
async def admin_webhook_off(message, shop_id, session_factory, cipher, settings):
    if shop_id is None:
        return
    args = _args(message)
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            hook = await PublicApiService(session, shop_id, cipher).disable_webhook(
                actor, int(args[0])
            )
            await session.commit()
        except (DomainError, ValueError, IndexError) as exc:
            await session.rollback()
            await _fail(message, settings, exc)
            return
    await message.answer(translate("webhook_disabled", _lang(settings), id=hook.id))
