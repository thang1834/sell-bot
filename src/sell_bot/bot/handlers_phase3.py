"""Phase 3 handlers: referral, loyalty, flash sale, Mini App, Stars, admin.

Customer commands are read-mostly; every money movement goes through the
service layer. Admin commands keep the explicit-command pattern of phase
1/2 with server-side role checks.
"""

from __future__ import annotations

import html
import json
import logging
import secrets
from datetime import timedelta

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LabeledPrice,
    WebAppInfo,
)
from sqlalchemy.ext.asyncio import AsyncSession

from sell_bot.config import Settings
from sell_bot.db.repositories import CustomerRepository
from sell_bot.i18n import translate
from sell_bot.payments.vcb_direct import set_vcb_credential
from sell_bot.security.roles import resolve_actor
from sell_bot.services.analytics import AnalyticsService
from sell_bot.services.common import format_datetime_vn, format_money, utcnow
from sell_bot.services.errors import DomainError
from sell_bot.services.growth import GrowthService
from sell_bot.services.orders import OrderService
from sell_bot.services.public_api import PublicApiService
from sell_bot.services.wallet import WalletService

logger = logging.getLogger(__name__)
router = Router(name="phase3")


async def _customer(session: AsyncSession, shop_id: int, user) -> tuple[int, str]:
    repo = CustomerRepository(session, shop_id)
    customer, _ = await repo.get_or_create(
        user.id, display_name=user.first_name or "", username=user.username
    )
    return customer.id, customer.language


async def _actor(session, message, shop_id, settings):
    return await resolve_actor(session, message.from_user.id, shop_id, settings.platform_admin_ids)


def _args(message) -> list[str]:
    return (message.text or "").split()[1:]


# -- Customer: referral / loyalty / flash / mini app --------------------------


@router.message(Command("referral"))
async def handle_referral(message, shop_id, session_factory, settings: Settings):
    if shop_id is None or message.from_user is None:
        return
    args = _args(message)
    async with session_factory() as session:
        customer_id, language = await _customer(session, shop_id, message.from_user)
        growth = GrowthService(session, shop_id)
        try:
            if args:
                await growth.link_referral(customer_id, args[0])
                await session.commit()
                await message.answer(translate("referral_linked", language))
                return
            config = await growth.config()
            if not config.referral_enabled:
                await session.commit()
                await message.answer(translate("referral_disabled", language))
                return
            code = await growth.ensure_referral_code(customer_id)
            stats = await growth.referral_stats(customer_id)
            await session.commit()
        except DomainError as exc:
            await session.rollback()
            await message.answer(translate("error_generic", language, detail=html.escape(str(exc))))
            return
    await message.answer(
        translate(
            "referral_title",
            language,
            code=code,
            count=stats["referred_customers"],
            earned=format_money(stats["commission_earned_vnd"]),
        )
    )


@router.message(Command("loyalty", "hang"))
async def handle_loyalty(message, shop_id, session_factory, settings: Settings):
    if shop_id is None or message.from_user is None:
        return
    async with session_factory() as session:
        customer_id, language = await _customer(session, shop_id, message.from_user)
        status = await GrowthService(session, shop_id).loyalty_status(customer_id)
        balance = await WalletService(session, shop_id).balance(customer_id)
        await session.commit()
    text = translate(
        "loyalty_title",
        language,
        tier=status.tier_name or translate("loyalty_none", language),
        percent=status.discount_percent,
        spent=format_money(status.total_spent_vnd),
    )
    if status.next_tier_name:
        text += translate(
            "loyalty_next",
            language,
            tier=status.next_tier_name,
            min_spent=format_money(status.next_tier_min_vnd or 0),
        )
    text += f"\n{translate('wallet_title', language, balance=format_money(balance))}"
    await message.answer(text)


@router.message(Command("flash"))
async def handle_flash(message, shop_id, session_factory, settings: Settings):
    if shop_id is None or message.from_user is None:
        return
    async with session_factory() as session:
        _customer_id, language = await _customer(session, shop_id, message.from_user)
        quotes = await GrowthService(session, shop_id).list_active_flash_sales()
        await session.commit()
    if not quotes:
        await message.answer(translate("flash_none", language))
        return
    lines = [translate("flash_title", language)]
    for quote in quotes:
        minutes = max(0, int((quote.ends_at - utcnow()).total_seconds() // 60))
        lines.append(
            translate(
                "flash_line",
                language,
                variant=quote.sale.variant_id,
                price=format_money(quote.unit_price_vnd),
                remaining=quote.remaining_units,
                ends=format_datetime_vn(quote.ends_at),
                minutes=minutes,
            )
        )
    await message.answer("\n".join(lines))


@router.message(Command("app"))
async def handle_miniapp(message, shop_id, session_factory, settings: Settings):
    if shop_id is None or message.from_user is None:
        return
    async with session_factory() as session:
        _customer_id, language = await _customer(session, shop_id, message.from_user)
        await session.commit()
    if not settings.mini_app_base_url.startswith("https://"):
        await message.answer(translate("miniapp_unavailable", language))
        return
    url = f"{settings.mini_app_base_url.rstrip('/')}/miniapp/?shop_id={shop_id}"
    markup = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=translate("btn_miniapp", language),
                    web_app=WebAppInfo(url=url),
                )
            ]
        ]
    )
    await message.answer(translate("btn_miniapp", language), reply_markup=markup)


# -- Telegram Stars (43) --------------------------------------------------------


@router.callback_query(F.data.startswith("buystars:"))
async def handle_buy_stars(callback, shop_id, session_factory, cipher, settings):
    if shop_id is None or callback.message is None:
        await callback.answer()
        return
    _action, variant_id, qty, nonce = callback.data.split(":")
    async with session_factory() as session:
        customer_id, language = await _customer(session, shop_id, callback.from_user)
        orders = OrderService(
            session,
            shop_id,
            cipher,
            reservation_ttl_minutes=settings.stock_reservation_ttl_minutes,
            payment_ttl_minutes=settings.payment_intent_ttl_minutes,
        )
        try:
            result = await orders.create_stars_order(
                customer_id,
                int(variant_id),
                int(qty),
                idempotency_key=f"tg-stars:{customer_id}:{nonce}",
            )
            await session.commit()
        except DomainError as exc:
            await session.rollback()
            await callback.answer(str(exc), show_alert=True)
            return
        order = result.order
    await callback.message.answer_invoice(
        title=translate("stars_invoice_title", language, order=order.id),
        description=translate(
            "stars_invoice_desc", language, stars=order.stars_amount, order=order.id
        ),
        payload=f"stars:{shop_id}:{order.id}:{customer_id}",
        currency="XTR",
        prices=[LabeledPrice(label=f"Order #{order.id}", amount=order.stars_amount)],
    )
    await callback.answer()


@router.pre_checkout_query()
async def handle_pre_checkout(query, shop_id, session_factory, cipher, settings):
    try:
        _kind, payload_shop, order_id, _customer_id = query.invoice_payload.split(":")
        if shop_id is None or int(payload_shop) != shop_id:
            raise ValueError("shop mismatch")
        async with session_factory() as session:
            from sqlalchemy import select

            from sell_bot.db.models import Order

            order = await session.scalar(
                select(Order).where(Order.shop_id == shop_id, Order.id == int(order_id))
            )
            ok = (
                order is not None
                and order.status == "pending_payment"
                and order.payment_method == "stars"
                and query.currency == "XTR"
                and query.total_amount == order.stars_amount
            )
    except Exception:
        ok = False
    await query.answer(
        ok=ok,
        error_message=None if ok else translate("stars_not_payable", settings.default_language),
    )


@router.message(F.successful_payment)
async def handle_successful_payment(message, shop_id, session_factory, cipher, settings):
    payment = message.successful_payment
    if shop_id is None or payment is None or message.from_user is None:
        return
    try:
        _kind, payload_shop, order_id, customer_id = payment.invoice_payload.split(":")
        if int(payload_shop) != shop_id:
            return
    except (ValueError, AttributeError):
        return
    async with session_factory() as session:
        _cid, language = await _customer(session, shop_id, message.from_user)
        orders = OrderService(session, shop_id, cipher)
        try:
            result = await orders.fulfil_stars_payment(
                int(order_id),
                int(customer_id),
                telegram_charge_id=payment.telegram_payment_charge_id,
                stars_amount=payment.total_amount,
            )
            await session.commit()
        except DomainError as exc:
            await session.rollback()
            logger.exception("stars fulfil failed shop=%s order=%s", shop_id, order_id)
            await message.answer(translate("error_generic", language, detail=html.escape(str(exc))))
            return
    if result.contents:
        text = "\n".join(
            [translate("order_delivered_notice", language, order=result.order.id)]
            + [f"<code>{html.escape(content)}</code>" for content in result.contents]
        )
        await message.answer(text)
    elif result.order is not None:
        await message.answer(translate("awaiting_delivery", language, order=result.order.id))


# -- Admin ----------------------------------------------------------------------


@router.message(Command("admin_growth"))
async def admin_growth(message, shop_id, session_factory, cipher, settings):
    """Usage: /admin_growth referral_percent tiers_json stars vnd_per_star.

    Example: /admin_growth 5 [{"name":"Silver","min_spent_vnd":1000000,
    "discount_percent":3}] on 500  (use - to keep a value unchanged)
    """
    if shop_id is None or message.from_user is None:
        return
    args = _args(message)
    async with session_factory() as session:
        _cid, language = await _customer(session, shop_id, message.from_user)
        actor = await _actor(session, message, shop_id, settings)
        growth = GrowthService(session, shop_id)
        try:
            fields: dict = {}
            if len(args) >= 1 and args[0] != "-":
                percent = float(args[0])
                fields["referral_enabled"] = percent > 0
                fields["referral_commission_bps"] = int(percent * 100)
            if len(args) >= 2 and args[1] != "-":
                fields["loyalty_tiers"] = json.loads(args[1])
            if len(args) >= 3 and args[2] != "-":
                fields["stars_enabled"] = args[2].lower() in ("on", "true", "1")
            if len(args) >= 4 and args[3] != "-":
                fields["vnd_per_star"] = int(args[3])
            config = await growth.update_config(actor, **fields)
            await session.commit()
        except (DomainError, ValueError, json.JSONDecodeError) as exc:
            await session.rollback()
            await message.answer(translate("error_generic", language, detail=html.escape(str(exc))))
            return
    await message.answer(
        translate(
            "growth_summary",
            language,
            referral=translate("state_on" if config.referral_enabled else "state_off", language),
            percent=f"{config.referral_commission_bps / 100:g}",
            tiers=len(config.loyalty_tiers or []),
            stars=translate("state_on" if config.stars_enabled else "state_off", language),
            price=format_money(config.vnd_per_star),
        )
    )


@router.message(Command("admin_flash"))
async def admin_flash(message, shop_id, session_factory, cipher, settings):
    """Usage: /admin_flash <variant_id> <sale_price> <hours> <max_units>"""
    if shop_id is None or message.from_user is None:
        return
    args = _args(message)
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            if len(args) != 4:
                raise DomainError(
                    "usage: /admin_flash &lt;variant&gt; &lt;price&gt; &lt;hours&gt; &lt;units&gt;"
                )
            now = utcnow()
            sale = await GrowthService(session, shop_id).create_flash_sale(
                actor,
                int(args[0]),
                sale_price_vnd=int(args[1]),
                starts_at=now,
                ends_at=now + timedelta(hours=float(args[2])),
                max_units=int(args[3]),
            )
            await session.commit()
        except (DomainError, ValueError) as exc:
            await session.rollback()
            await message.answer(
                translate("error_generic", settings.default_language, detail=html.escape(str(exc)))
            )
            return
    await message.answer(
        translate(
            "flash_created",
            settings.default_language,
            id=sale.id,
            variant=sale.variant_id,
            price=format_money(sale.sale_price_vnd),
            units=sale.max_units,
            ends=format_datetime_vn(sale.ends_at),
        )
    )


@router.message(Command("admin_api_key"))
async def admin_api_key(message, shop_id, session_factory, cipher, settings):
    """Usage: /admin_api_key <name> — key is shown exactly once."""
    if shop_id is None or message.from_user is None:
        return
    args = _args(message)
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            _key, raw_key = await PublicApiService(session, shop_id, cipher).create_api_key(
                actor, " ".join(args) or "default"
            )
            await session.commit()
        except DomainError as exc:
            await session.rollback()
            await message.answer(
                translate("error_generic", settings.default_language, detail=html.escape(str(exc)))
            )
            return
    await message.answer(
        translate("api_key_created", settings.default_language, key=html.escape(raw_key))
    )


@router.message(Command("admin_webhook"))
async def admin_webhook(message, shop_id, session_factory, cipher, settings):
    """Usage: /admin_webhook <https-url> — signing secret shown once."""
    if shop_id is None or message.from_user is None:
        return
    args = _args(message)
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            if not args:
                raise DomainError("usage: /admin_webhook &lt;https-url&gt;")
            endpoint, secret = await PublicApiService(session, shop_id, cipher).create_webhook(
                actor, args[0]
            )
            await session.commit()
        except DomainError as exc:
            await session.rollback()
            await message.answer(
                translate("error_generic", settings.default_language, detail=html.escape(str(exc)))
            )
            return
    await message.answer(
        translate(
            "webhook_created",
            settings.default_language,
            id=endpoint.id,
            secret=html.escape(secret),
        )
    )


@router.message(Command("admin_forecast"))
async def admin_forecast(message, shop_id, session_factory, cipher, settings):
    if shop_id is None or message.from_user is None:
        return
    args = _args(message)
    days = int(args[0]) if args and args[0].isdigit() else 30
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            rows = await AnalyticsService(session, shop_id).variant_forecast(
                actor, window_days=days
            )
            trend = await AnalyticsService(session, shop_id).daily_trend(actor, days=7)
        except DomainError as exc:
            await message.answer(
                translate("error_generic", settings.default_language, detail=html.escape(str(exc)))
            )
            return
    lines = [translate("forecast_title", settings.default_language, days=days)]
    for row in rows[:15]:
        days_left = row["days_of_stock_left"]
        lines.append(
            translate(
                "forecast_line",
                settings.default_language,
                product=html.escape(row["product_name"]),
                variant=html.escape(row["variant_label"]),
                sold=row["sold_units"],
                stock=row["available_stock"],
                days_left=days_left if days_left is not None else "—",
                reorder=row["suggested_reorder_qty"],
                urgency=row["urgency"],
            )
        )
    lines.append(
        translate(
            "forecast_revenue_7d",
            settings.default_language,
            values=", ".join(format_money(day["revenue_vnd"]) for day in trend),
        )
    )
    await message.answer("\n".join(lines)[:4000])


@router.message(Command("admin_vcb_direct"))
async def admin_vcb_direct(message, shop_id, session_factory, cipher, settings):
    """Usage: /admin_vcb_direct <username> <password> <account> on|off.

    Credentials are encrypted at rest; delete the command message after
    sending. Direct mode also needs VCB_DIRECT_ENABLED on the platform.
    """
    if shop_id is None or message.from_user is None:
        return
    args = _args(message)
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            if len(args) != 4:
                raise DomainError(
                    "usage: /admin_vcb_direct &lt;username&gt; "
                    "&lt;password&gt; &lt;account&gt; on|off"
                )
            enabled = args[3].lower() in ("on", "true", "1")
            await set_vcb_credential(
                session,
                shop_id,
                cipher,
                actor,
                username=args[0],
                password=args[1],
                account_no=args[2],
                enabled=enabled,
            )
            await session.commit()
        except DomainError as exc:
            await session.rollback()
            await message.answer(
                translate("error_generic", settings.default_language, detail=html.escape(str(exc)))
            )
            return
    state = translate("state_on" if enabled else "vcb_direct_off_state", settings.default_language)
    await message.answer(translate("vcb_direct_state", settings.default_language, state=state))


__all__ = ["router", "secrets"]
