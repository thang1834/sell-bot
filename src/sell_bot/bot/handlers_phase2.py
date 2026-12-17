"""Phase 2 handlers: shop admin, warranty, promo, broadcast, reports.

Customer flows edit the live message in place; admin operations are explicit
commands with server-side role checks in the service layer. Shop identity
always comes from the receiving bot (middleware).
"""

from __future__ import annotations

import asyncio
import html
import json
import logging
import secrets
from datetime import timedelta

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import BufferedInputFile
from sqlalchemy.ext.asyncio import AsyncSession

from sell_bot.bot.keyboards import two_column, with_rows
from sell_bot.config import Settings
from sell_bot.db.repositories import CustomerRepository
from sell_bot.i18n import translate
from sell_bot.security.roles import Role, resolve_actor
from sell_bot.services.catalog import CatalogService
from sell_bot.services.common import format_money, utcnow
from sell_bot.services.engagement import EngagementService
from sell_bot.services.errors import DomainError
from sell_bot.services.manual_reconciliation import ManualReconciliationService
from sell_bot.services.notifications import recipient_language, shop_member_telegram_ids
from sell_bot.services.promos import PromoService
from sell_bot.services.reports import ReportService
from sell_bot.services.wallet import WalletService
from sell_bot.services.warranty import WarrantyService

logger = logging.getLogger(__name__)
router = Router(name="phase2")


class Flow2(StatesGroup):
    ticket_reason = State()
    promo_code = State()


async def _customer(session: AsyncSession, shop_id: int, user) -> tuple[int, str]:
    repo = CustomerRepository(session, shop_id)
    customer, _ = await repo.get_or_create(
        user.id, display_name=user.first_name or "", username=user.username
    )
    return customer.id, customer.language


async def _actor(session, message, shop_id, settings):
    return await resolve_actor(session, message.from_user.id, shop_id, settings.platform_admin_ids)


async def _reply(message, text: str) -> None:
    await message.answer(html.escape(text)[:4000])


async def _sensitive_ok(limiter, shop_id, user_id, action) -> bool:
    if limiter is None:
        return True
    return await limiter.allow(shop_id, user_id, action)


# -- Customer: support / tickets / stock alerts / broadcast opt-out ------------


@router.callback_query(F.data == "menu:support")
async def handle_support_v2(callback, shop_id, session_factory, settings: Settings):
    language = settings.default_language
    if shop_id is not None:
        async with session_factory() as session:
            _cid, language = await _customer(session, shop_id, callback.from_user)
            await session.commit()
    if callback.message is not None:
        await callback.message.edit_text(
            translate("support_title_v2", language),
            reply_markup=with_rows(
                [],
                [
                    [
                        (translate("menu_orders", language), "orders:1"),
                        (translate("btn_my_tickets", language), "tickets:mine"),
                    ],
                    [(translate("btn_home", language), "home")],
                ],
            ),
        )
    await callback.answer()


@router.callback_query(F.data == "tickets:mine")
async def handle_my_tickets(callback, shop_id, session_factory, cipher, settings):
    if shop_id is None or callback.message is None:
        await callback.answer()
        return
    async with session_factory() as session:
        customer_id, language = await _customer(session, shop_id, callback.from_user)
        tickets = await WarrantyService(session, shop_id, cipher).my_tickets(customer_id)
        await session.commit()
    lines = [translate("my_tickets_title", language)]
    if not tickets:
        lines.append(translate("no_tickets", language))
    for ticket in tickets:
        lines.append(
            f"#{ticket.id}"
            + translate("ticket_order_ref", language, order=ticket.order_id)
            + f" · {ticket.status}"
            + (f" · {ticket.resolution}" if ticket.resolution else "")
        )
    await callback.message.edit_text(
        html.escape("\n".join(lines)),
        reply_markup=two_column([(translate("btn_home", language), "home")]),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("ticket:new:"))
async def handle_ticket_start(callback, state: FSMContext, settings: Settings):
    delivery_id = int(callback.data.split(":")[2])
    await state.set_state(Flow2.ticket_reason)
    await state.update_data(delivery_id=delivery_id)
    if callback.message is not None:
        await callback.message.answer(translate("ticket_prompt", settings.default_language))
    await callback.answer()


@router.message(Flow2.ticket_reason)
async def handle_ticket_reason(
    message,
    state: FSMContext,
    shop_id,
    session_factory,
    cipher,
    settings,
    sensitive_rate_limiter=None,
):
    data = await state.get_data()
    await state.clear()
    if shop_id is None:
        return
    if not await _sensitive_ok(sensitive_rate_limiter, shop_id, message.from_user.id, "ticket"):
        await message.answer(translate("rate_limited", settings.default_language))
        return
    async with session_factory() as session:
        customer_id, language = await _customer(session, shop_id, message.from_user)
        try:
            result = await WarrantyService(session, shop_id, cipher).create_ticket(
                customer_id, int(data["delivery_id"]), message.text or ""
            )
            await session.commit()
        except DomainError as exc:
            await session.rollback()
            await _reply(message, str(exc))
            return
        for event in result.events:
            for telegram_id in await shop_member_telegram_ids(session, shop_id):
                try:
                    await message.bot.send_message(
                        telegram_id,
                        html.escape(
                            event.render(await recipient_language(session, shop_id, telegram_id))
                        ),
                    )
                except Exception:
                    logger.info("ticket notify skipped shop=%s", shop_id)
    await message.answer(translate("ticket_created", language, ticket=result.ticket.id))


@router.callback_query(F.data.startswith("stockalert:"))
async def handle_stock_alert(callback, shop_id, session_factory, settings):
    if shop_id is None:
        await callback.answer()
        return
    variant_id = int(callback.data.split(":")[1])
    async with session_factory() as session:
        customer_id, language = await _customer(session, shop_id, callback.from_user)
        try:
            await EngagementService(session, shop_id).subscribe_stock_alert(customer_id, variant_id)
            await session.commit()
        except DomainError as exc:
            await session.rollback()
            await callback.answer(str(exc), show_alert=True)
            return
    await callback.answer(translate("stock_alert_on", language), show_alert=True)


@router.callback_query(F.data.startswith("stockalertoff:"))
async def handle_stock_alert_off(callback, shop_id, session_factory, settings):
    if shop_id is None:
        await callback.answer()
        return
    variant_id = int(callback.data.split(":")[1])
    async with session_factory() as session:
        customer_id, language = await _customer(session, shop_id, callback.from_user)
        await EngagementService(session, shop_id).unsubscribe_stock_alert(customer_id, variant_id)
        await session.commit()
    await callback.answer(translate("stock_alert_off", language), show_alert=True)


@router.message(Command("broadcast_off"))
async def handle_broadcast_off(message, shop_id, session_factory, settings):
    if shop_id is None:
        return
    async with session_factory() as session:
        customer_id, language = await _customer(session, shop_id, message.from_user)
        await EngagementService(session, shop_id).set_broadcast_opt_out(customer_id, True)
        await session.commit()
    await message.answer(translate("broadcast_off_done", language))


@router.message(Command("broadcast_on"))
async def handle_broadcast_on(message, shop_id, session_factory, settings):
    if shop_id is None:
        return
    async with session_factory() as session:
        customer_id, language = await _customer(session, shop_id, message.from_user)
        await EngagementService(session, shop_id).set_broadcast_opt_out(customer_id, False)
        await session.commit()
    await message.answer(translate("broadcast_on_done", language))


# -- Customer: promo code at checkout -------------------------------------------


@router.callback_query(F.data.startswith("promo:ask:"))
async def handle_promo_ask(callback, state: FSMContext, settings: Settings):
    _promo, _ask, variant_id, qty = callback.data.split(":")
    await state.set_state(Flow2.promo_code)
    await state.update_data(variant_id=int(variant_id), qty=int(qty))
    if callback.message is not None:
        await callback.message.answer(translate("promo_prompt", settings.default_language))
    await callback.answer()


@router.message(Flow2.promo_code)
async def handle_promo_code(
    message,
    state: FSMContext,
    shop_id,
    session_factory,
    cipher,
    settings,
    sensitive_rate_limiter=None,
):
    data = await state.get_data()
    if shop_id is None:
        await state.clear()
        return
    if not await _sensitive_ok(sensitive_rate_limiter, shop_id, message.from_user.id, "promo"):
        await state.clear()
        await message.answer(translate("rate_limited", settings.default_language))
        return
    variant_id, qty = int(data["variant_id"]), int(data["qty"])
    code = (message.text or "").strip()
    async with session_factory() as session:
        customer_id, language = await _customer(session, shop_id, message.from_user)
        catalog = CatalogService(session, shop_id, cipher)
        variant = await catalog.get_variant(variant_id)
        product = await catalog.get_product(variant.product_id)
        subtotal = variant.price_vnd * qty
        try:
            promo, discount = await PromoService(session, shop_id).quote(
                code, customer_id=customer_id, variant_id=variant_id, subtotal_vnd=subtotal
            )
        except DomainError as exc:
            await session.rollback()
            await state.clear()
            await _reply(message, str(exc))
            return
        balance = await WalletService(session, shop_id).balance(customer_id)
        await session.commit()
    await state.update_data(promo_code=promo.code)
    await state.set_state(None)
    total = subtotal - discount
    nonce = secrets.token_hex(4)
    label = " ".join(p for p in [variant.duration_label, variant.label] if p)
    text = translate(
        "promo_applied",
        language,
        code=promo.code,
        discount=format_money(discount),
        total=format_money(total),
    )
    text += "\n" + translate(
        "confirm_title",
        language,
        product=html.escape(product.name),
        variant=html.escape(label),
        qty=qty,
        price=format_money(variant.price_vnd),
        total=format_money(total),
        balance=format_money(balance),
        after=format_money(balance - total),
    )
    rows = []
    if balance >= total:
        rows.append([(translate("btn_pay_wallet", language), f"buyw:{variant_id}:{qty}:{nonce}")])
    rows.append([(translate("btn_pay_qr", language), f"buyq:{variant_id}:{qty}:{nonce}")])
    rows.append([(translate("btn_home", language), "home")])
    await message.answer(text, reply_markup=with_rows([], rows))


# -- Shop admin: catalog & stock (25-26) -----------------------------------------


@router.message(Command("admin_menu"))
async def admin_menu(message, shop_id, session_factory, settings):
    if shop_id is None:
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
    if not actor.has_at_least(Role.SHOP_STAFF):
        await message.answer(translate("admin_only", settings.default_language))
        return
    await message.answer(translate("admin_menu_text", settings.default_language))


async def _admin_catalog_edit(message, shop_id, session_factory, cipher, settings, kind):
    parts = (message.text or "").split(maxsplit=3)
    if shop_id is None or len(parts) < 3:
        await _reply(
            message,
            translate(
                "usage_generic",
                settings.default_language,
                usage="/admin_edit_* &lt;id&gt; &lt;field&gt; &lt;value&gt;",
            ),
        )
        return
    target_id, field = int(parts[1]), parts[2]
    value = parts[3] if len(parts) > 3 else ""
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        catalog = CatalogService(session, shop_id, cipher)
        try:
            if kind == "category":
                kwargs = {
                    "name": {"name": value},
                    "sort": {"sort_order": int(value)},
                    "hide": {"is_visible": False},
                    "show": {"is_visible": True},
                }[field]
                obj = await catalog.update_category(actor, target_id, **kwargs)
            elif kind == "product":
                kwargs = {
                    "name": {"name": value},
                    "sort": {"sort_order": int(value)},
                    "hide": {"is_visible": False},
                    "show": {"is_visible": True},
                }[field]
                obj = await catalog.update_product(actor, target_id, **kwargs)
            else:
                kwargs = {
                    "price": {"price_vnd": int(value)},
                    "sort": {"sort_order": int(value)},
                    "hide": {"is_visible": False},
                    "show": {"is_visible": True},
                    "maxqty": {"max_qty_per_order": int(value)},
                    "maxcustomer": {"max_qty_per_customer": int(value)},
                }[field]
                obj = await catalog.update_variant(actor, target_id, **kwargs)
            await session.commit()
            text = f"{kind} #{obj.id} updated"
        except Exception as exc:
            await session.rollback()
            text = str(exc)
    await _reply(message, text)


@router.message(Command("admin_edit_category"))
async def admin_edit_category(message, shop_id, session_factory, cipher, settings):
    await _admin_catalog_edit(message, shop_id, session_factory, cipher, settings, "category")


@router.message(Command("admin_edit_product"))
async def admin_edit_product(message, shop_id, session_factory, cipher, settings):
    await _admin_catalog_edit(message, shop_id, session_factory, cipher, settings, "product")


@router.message(Command("admin_edit_variant"))
async def admin_edit_variant(message, shop_id, session_factory, cipher, settings):
    await _admin_catalog_edit(message, shop_id, session_factory, cipher, settings, "variant")


@router.message(Command("admin_categories"))
async def admin_categories(message, shop_id, session_factory, cipher, settings):
    if shop_id is None:
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        if not actor.has_at_least(Role.SHOP_STAFF):
            await message.answer(translate("admin_only", settings.default_language))
            return
        categories = await CatalogService(session, shop_id, cipher).list_categories(
            visible_only=False
        )
        await session.commit()
    lines = [f"#{c.id} {c.name} sort={c.sort_order} visible={c.is_visible}" for c in categories]
    await _reply(message, "\n".join(lines) or "no categories")


@router.message(Command("admin_products"))
async def admin_products(message, shop_id, session_factory, cipher, settings):
    if shop_id is None:
        return
    parts = (message.text or "").split()
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        if not actor.has_at_least(Role.SHOP_STAFF):
            await message.answer(translate("admin_only", settings.default_language))
            return
        products = await CatalogService(session, shop_id, cipher).list_products_admin(
            int(parts[1]) if len(parts) > 1 else None
        )
        await session.commit()
    lines = [
        f"#{p.id} [{p.category_id}] {p.name} sort={p.sort_order} visible={p.is_visible}"
        for p in products
    ]
    await _reply(message, "\n".join(lines) or "no products")


@router.message(Command("admin_stock_detail"))
async def admin_stock_detail(message, shop_id, session_factory, cipher, settings):
    if shop_id is None:
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        if not actor.has_at_least(Role.SHOP_STAFF):
            await message.answer(translate("admin_only", settings.default_language))
            return
        detail = await CatalogService(session, shop_id, cipher).stock_detail()
        await session.commit()
    lines = [
        f"variant #{d['variant_id']} {d['label']}: available={d['available']} "
        f"reserved={d['reserved']} sold={d['sold']} void={d['void']}"
        + (" LOW" if d["low_stock"] else "")
        for d in detail
    ]
    await _reply(message, "\n".join(lines) or "no variants")


@router.message(Command("admin_void_stock"))
async def admin_void_stock(message, shop_id, session_factory, cipher, settings):
    parts = (message.text or "").split(maxsplit=2)
    if shop_id is None or len(parts) < 2:
        await _reply(
            message,
            translate(
                "usage_generic",
                settings.default_language,
                usage="/admin_void_stock &lt;stock_id&gt; &lt;reason&gt;",
            ),
        )
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            item = await CatalogService(session, shop_id, cipher).void_stock_item(
                actor, int(parts[1]), reason=parts[2] if len(parts) > 2 else ""
            )
            await session.commit()
            text = f"stock #{item.id} voided"
        except Exception as exc:
            await session.rollback()
            text = str(exc)
    await _reply(message, text)


# -- Shop admin: warranty (27-28) -------------------------------------------------


async def _notify_ticket_customer(message, result, language_key, **params):
    if result.customer_telegram_id:
        text = translate(language_key, result.customer_language, **params)
        if result.contents:
            text += "\n" + "\n".join(
                f"<code>{html.escape(content)}</code>" for content in result.contents
            )
        try:
            await message.bot.send_message(result.customer_telegram_id, text)
        except Exception:
            logger.info("ticket customer notify skipped ticket=%s", result.ticket.id)


@router.message(Command("admin_tickets"))
async def admin_tickets(message, shop_id, session_factory, cipher, settings):
    if shop_id is None:
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        if not actor.has_at_least(Role.SHOP_STAFF):
            await message.answer(translate("admin_only", settings.default_language))
            return
        tickets = await WarrantyService(session, shop_id, cipher).open_tickets()
        await session.commit()
    lines = [
        f"#{t.id} order #{t.order_id} customer {t.customer_id}: {t.reason[:120]}" for t in tickets
    ]
    await _reply(message, "\n".join(lines) or "no open tickets")


@router.message(Command("admin_ticket_replace"))
async def admin_ticket_replace(message, shop_id, session_factory, cipher, settings):
    parts = (message.text or "").split(maxsplit=2)
    if shop_id is None or len(parts) < 2:
        await _reply(
            message,
            translate(
                "usage_generic",
                settings.default_language,
                usage="/admin_ticket_replace &lt;ticket_id&gt; [manual content]",
            ),
        )
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            result = await WarrantyService(session, shop_id, cipher).replace(
                actor,
                int(parts[1]),
                replacement_content=parts[2] if len(parts) > 2 else None,
            )
            await session.commit()
        except Exception as exc:
            await session.rollback()
            await _reply(message, str(exc))
            return
    await _notify_ticket_customer(message, result, "ticket_replaced", ticket=result.ticket.id)
    await _reply(message, f"ticket #{result.ticket.id} replaced")


@router.message(Command("admin_ticket_refund"))
async def admin_ticket_refund(message, shop_id, session_factory, cipher, settings):
    parts = (message.text or "").split()
    if shop_id is None or len(parts) < 2:
        await _reply(
            message,
            translate(
                "usage_generic",
                settings.default_language,
                usage="/admin_ticket_refund &lt;ticket_id&gt;",
            ),
        )
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            result = await WarrantyService(session, shop_id, cipher).refund(actor, int(parts[1]))
            await session.commit()
        except Exception as exc:
            await session.rollback()
            await _reply(message, str(exc))
            return
    await _notify_ticket_customer(
        message,
        result,
        "ticket_refunded",
        ticket=result.ticket.id,
        amount=format_money(result.ticket.refund_vnd),
    )
    await _reply(
        message, f"ticket #{result.ticket.id} refunded {format_money(result.ticket.refund_vnd)}"
    )


@router.message(Command("admin_ticket_reject"))
async def admin_ticket_reject(message, shop_id, session_factory, cipher, settings):
    parts = (message.text or "").split(maxsplit=2)
    if shop_id is None or len(parts) < 3:
        await _reply(
            message,
            translate(
                "usage_generic",
                settings.default_language,
                usage="/admin_ticket_reject &lt;ticket_id&gt; &lt;reason&gt;",
            ),
        )
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            result = await WarrantyService(session, shop_id, cipher).reject(
                actor, int(parts[1]), reason=parts[2]
            )
            await session.commit()
        except Exception as exc:
            await session.rollback()
            await _reply(message, str(exc))
            return
    await _notify_ticket_customer(
        message, result, "ticket_rejected", ticket=result.ticket.id, reason=parts[2]
    )
    await _reply(message, f"ticket #{result.ticket.id} rejected")


# -- Shop admin: promo (29) --------------------------------------------------------


@router.message(Command("admin_promo_add"))
async def admin_promo_add(message, shop_id, session_factory, settings):
    """Usage: /admin_promo_add CODE percent|fixed value [max_uses] [per_customer] [days]"""
    parts = (message.text or "").split()
    if shop_id is None or len(parts) < 4:
        await _reply(
            message,
            translate(
                "usage_generic",
                settings.default_language,
                usage="/admin_promo_add CODE percent|fixed value [max] [per] [days]",
            ),
        )
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            promo = await PromoService(session, shop_id).create_promo(
                actor,
                code=parts[1],
                kind=parts[2],
                value=int(parts[3]),
                max_uses=int(parts[4]) if len(parts) > 4 and int(parts[4]) else None,
                max_uses_per_customer=(int(parts[5]) if len(parts) > 5 and int(parts[5]) else None),
                ends_at=(
                    utcnow() + timedelta(days=int(parts[6]))
                    if len(parts) > 6 and int(parts[6])
                    else None
                ),
            )
            await session.commit()
            text = f"promo #{promo.id} {promo.code} {promo.kind} {promo.value}"
        except Exception as exc:
            await session.rollback()
            text = str(exc)
    await _reply(message, text)


@router.message(Command("admin_promos"))
async def admin_promos(message, shop_id, session_factory, settings):
    if shop_id is None:
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        if not actor.has_at_least(Role.SHOP_STAFF):
            await message.answer(translate("admin_only", settings.default_language))
            return
        promos = await PromoService(session, shop_id).list_promos()
        await session.commit()
    lines = [
        f"#{p.id} {p.code} {p.kind} {p.value} used={p.used_count}/{p.max_uses or '∞'} "
        f"active={p.is_active}"
        for p in promos
    ]
    await _reply(message, "\n".join(lines) or "no promos")


@router.message(Command("admin_promo_off"))
async def admin_promo_off(message, shop_id, session_factory, settings):
    parts = (message.text or "").split()
    if shop_id is None or len(parts) < 2:
        await _reply(
            message,
            translate(
                "usage_generic",
                settings.default_language,
                usage="/admin_promo_off &lt;promo_id&gt;",
            ),
        )
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            promo = await PromoService(session, shop_id).set_active(actor, int(parts[1]), False)
            await session.commit()
            text = f"promo {promo.code} deactivated"
        except Exception as exc:
            await session.rollback()
            text = str(exc)
    await _reply(message, text)


# -- Shop admin: broadcast (31) -----------------------------------------------------


@router.message(Command("admin_broadcast"))
async def admin_broadcast(message, shop_id, session_factory, settings, sensitive_rate_limiter=None):
    parts = (message.text or "").split(maxsplit=1)
    if shop_id is None or len(parts) < 2:
        await _reply(
            message,
            translate(
                "usage_generic", settings.default_language, usage="/admin_broadcast &lt;text&gt;"
            ),
        )
        return
    if not await _sensitive_ok(sensitive_rate_limiter, shop_id, message.from_user.id, "broadcast"):
        await message.answer(translate("rate_limited", settings.default_language))
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            plan = await EngagementService(session, shop_id).create_broadcast(actor, parts[1])
            campaign_id = plan.campaign.id
            deliveries = [
                (
                    d.id,
                    d.telegram_user_id,
                    await recipient_language(
                        session, shop_id, d.telegram_user_id, settings.default_language
                    ),
                )
                for d in plan.deliveries
            ]
            content = plan.campaign.content
            await session.commit()
        except Exception as exc:
            await session.rollback()
            await _reply(message, str(exc))
            return
    sent = failed = 0
    for index, (delivery_id, telegram_id, recipient_lang) in enumerate(deliveries):
        error = ""
        try:
            await message.bot.send_message(
                telegram_id,
                html.escape(content) + translate("broadcast_footer", recipient_lang),
            )
            sent += 1
            ok = True
        except Exception as exc:  # blocked bot, deactivated account, ...
            failed += 1
            ok = False
            error = type(exc).__name__
        async with session_factory() as session:
            await EngagementService(session, shop_id).mark_broadcast_result(
                delivery_id, sent=ok, error=error
            )
            await session.commit()
        if (index + 1) % 20 == 0:
            await asyncio.sleep(1)  # stay under Telegram bulk limits
    await _reply(
        message,
        f"broadcast #{campaign_id} done: sent={sent} failed={failed} recipients={len(deliveries)}",
    )


# -- Reports / audit / export (32, 35, 36) ------------------------------------------


@router.message(Command("admin_report"))
async def admin_report(message, shop_id, session_factory, cipher, settings):
    if shop_id is None:
        return
    parts = (message.text or "").split()
    days = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 30
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        service = ReportService(session, shop_id, cipher)
        try:
            report = await service.shop_report(actor, days=days)
        except Exception as exc:
            await _reply(message, str(exc))
            return
        csv_bytes = service.report_csv(report)
    text = translate(
        "report_shop",
        settings.default_language,
        days=days,
        shop=report["shop_name"],
        revenue=format_money(report["revenue_vnd"]),
        orders=f"{report['orders_paid']}/{report['orders_total']}",
        topups=format_money(report["topup_vnd"]),
        refunds=format_money(report["warranty_refund_vnd"]),
        discounts=format_money(report["discount_vnd"]),
        customers=report["customers"],
        tickets=report["open_tickets"],
        stock=report["stock"],
    )
    await _reply(message, text)
    await message.answer_document(
        BufferedInputFile(csv_bytes, filename=f"report-shop{shop_id}-{days}d.csv")
    )


@router.message(Command("admin_orders_csv"))
async def admin_orders_csv(message, shop_id, session_factory, cipher, settings):
    if shop_id is None:
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            data = await ReportService(session, shop_id, cipher).orders_csv(actor)
        except Exception as exc:
            await _reply(message, str(exc))
            return
    await message.answer_document(BufferedInputFile(data, filename=f"orders-shop{shop_id}.csv"))


@router.message(Command("platform_report"))
async def platform_report(message, session_factory, cipher, settings):
    parts = (message.text or "").split()
    days = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 30
    async with session_factory() as session:
        actor = await resolve_actor(
            session, message.from_user.id, None, settings.platform_admin_ids
        )
        try:
            report = await ReportService(session, 0, cipher).platform_report(actor, days=days)
        except Exception as exc:
            await _reply(message, str(exc))
            return
    lines = [translate("report_platform_title", settings.default_language, days=days)]
    for shop in report["shops"]:
        lines.append(
            translate(
                "report_platform_line",
                settings.default_language,
                shop=f"#{shop['shop_id']} {shop['shop_name']} [{shop['status']}]",
                revenue=format_money(shop["revenue_vnd"]),
                orders=shop["orders_paid"],
            )
        )
    await _reply(message, "\n".join(lines))


@router.message(Command("admin_audit"))
async def admin_audit(message, shop_id, session_factory, cipher, settings):
    if shop_id is None:
        return
    parts = (message.text or "").split()
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            logs = await ReportService(session, shop_id, cipher).audit_logs(
                actor, action=parts[1] if len(parts) > 1 else ""
            )
        except Exception as exc:
            await _reply(message, str(exc))
            return
    lines = [
        f"#{log.id} {log.action} {log.target_type}:{log.target_id} "
        f"by {log.actor_role} {log.actor_telegram_id}"
        for log in logs
    ]
    await _reply(message, "\n".join(lines) or "no audit logs")


@router.message(Command("platform_audit"))
async def platform_audit(message, session_factory, cipher, settings):
    parts = (message.text or "").split()
    if len(parts) < 2:
        await _reply(
            message,
            translate(
                "usage_generic",
                settings.default_language,
                usage="/platform_audit &lt;shop_id&gt; [action]",
            ),
        )
        return
    shop_id = int(parts[1])
    async with session_factory() as session:
        actor = await resolve_actor(
            session, message.from_user.id, shop_id, settings.platform_admin_ids
        )
        try:
            logs = await ReportService(session, shop_id, cipher).audit_logs(
                actor, action=parts[2] if len(parts) > 2 else ""
            )
        except Exception as exc:
            await _reply(message, str(exc))
            return
    lines = [f"#{log.id} {log.action} {log.target_type}:{log.target_id}" for log in logs]
    await _reply(message, "\n".join(lines) or "no audit logs")


@router.message(Command("admin_lookup"))
async def admin_lookup(message, shop_id, session_factory, cipher, settings):
    parts = (message.text or "").split()
    if shop_id is None or len(parts) < 2:
        await _reply(
            message,
            translate(
                "usage_generic",
                settings.default_language,
                usage="/admin_lookup &lt;telegram_user_id&gt;",
            ),
        )
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            data = await ReportService(session, shop_id, cipher).customer_wallet_lookup(
                actor, int(parts[1])
            )
        except Exception as exc:
            await _reply(message, str(exc))
            return
    await _reply(message, json.dumps(data, ensure_ascii=False, indent=1))


@router.message(Command("admin_export"))
async def admin_export(message, shop_id, session_factory, cipher, settings):
    await _admin_export(message, shop_id, session_factory, cipher, settings, False)


@router.message(Command("admin_export_stock"))
async def admin_export_stock(message, shop_id, session_factory, cipher, settings):
    await _admin_export(message, shop_id, session_factory, cipher, settings, True)


async def _admin_export(message, shop_id, session_factory, cipher, settings, with_stock):
    if shop_id is None:
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            data = await ReportService(session, shop_id, cipher).export_shop_data(
                actor, include_stock_contents=with_stock
            )
            await session.commit()
        except Exception as exc:
            await session.rollback()
            await _reply(message, str(exc))
            return
    payload = json.dumps(data, ensure_ascii=False, indent=2).encode()
    await message.answer_document(BufferedInputFile(payload, filename=f"shop{shop_id}-export.json"))


# -- Blocks (33) ---------------------------------------------------------------------


@router.message(Command("admin_block"))
async def admin_block(message, shop_id, session_factory, settings):
    parts = (message.text or "").split(maxsplit=2)
    if shop_id is None or len(parts) < 2:
        await _reply(
            message,
            translate(
                "usage_generic",
                settings.default_language,
                usage="/admin_block &lt;telegram_user_id&gt; &lt;reason&gt;",
            ),
        )
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        service = EngagementService(session, shop_id)
        try:
            customer = await service.find_customer_by_telegram(int(parts[1]))
            await service.block_customer(
                actor, customer.id, reason=parts[2] if len(parts) > 2 else ""
            )
            await session.commit()
            text = f"blocked customer {customer.id}"
        except Exception as exc:
            await session.rollback()
            text = str(exc)
    await _reply(message, text)


@router.message(Command("admin_unblock"))
async def admin_unblock(message, shop_id, session_factory, settings):
    parts = (message.text or "").split()
    if shop_id is None or len(parts) < 2:
        await _reply(
            message,
            translate(
                "usage_generic",
                settings.default_language,
                usage="/admin_unblock &lt;telegram_user_id&gt;",
            ),
        )
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        service = EngagementService(session, shop_id)
        try:
            customer = await service.find_customer_by_telegram(int(parts[1]))
            await service.unblock_customer(actor, customer.id)
            await session.commit()
            text = f"unblocked customer {customer.id}"
        except Exception as exc:
            await session.rollback()
            text = str(exc)
    await _reply(message, text)


@router.message(Command("admin_blocked"))
async def admin_blocked(message, shop_id, session_factory, settings):
    if shop_id is None:
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        if not actor.has_at_least(Role.SHOP_STAFF):
            await message.answer(translate("admin_only", settings.default_language))
            return
        customers = await EngagementService(session, shop_id).blocked_customers()
        await session.commit()
    lines = [f"customer {c.id} telegram {c.telegram_user_id}" for c in customers]
    await _reply(message, "\n".join(lines) or "no blocked customers")


# -- Manual reconciliation (34) --------------------------------------------------------


@router.message(Command("admin_recon"))
async def admin_recon(message, shop_id, session_factory, cipher, settings):
    if shop_id is None:
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        if not actor.has_at_least(Role.SHOP_STAFF):
            await message.answer(translate("admin_only", settings.default_language))
            return
        cases = await ManualReconciliationService(session, shop_id, cipher).open_cases()
        await session.commit()
    lines = [
        f"case #{c.id} tx={c.bank_tx_id} {format_money(c.amount_vnd)} "
        f"code={c.payment_code or '-'} customer={c.customer_id or '-'} {c.description[:80]}"
        for c in cases
    ]
    await _reply(message, "\n".join(lines) or "no open manual reconciliation cases")


@router.message(Command("admin_recon_add"))
async def admin_recon_add(message, shop_id, session_factory, cipher, settings):
    parts = (message.text or "").split(maxsplit=4)
    if shop_id is None or len(parts) < 3:
        await _reply(
            message,
            translate(
                "usage_generic",
                settings.default_language,
                usage="/admin_recon_add &lt;bank_tx&gt; &lt;amount&gt; [code] [description]",
            ),
        )
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            case = await ManualReconciliationService(session, shop_id, cipher).open_case(
                actor,
                bank_tx_id=parts[1],
                amount_vnd=int(parts[2]),
                payment_code=parts[3] if len(parts) > 3 else "",
                description=parts[4] if len(parts) > 4 else "",
            )
            await session.commit()
            text = f"case #{case.id} opened"
        except Exception as exc:
            await session.rollback()
            text = str(exc)
    await _reply(message, text)


async def _recon_action(message, shop_id, session_factory, cipher, settings, action):
    parts = (message.text or "").split(maxsplit=2)
    if shop_id is None or len(parts) < 2:
        await _reply(
            message,
            translate(
                "usage_generic",
                settings.default_language,
                usage=f"/admin_recon_{action} &lt;case_id&gt; ...",
            ),
        )
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        service = ManualReconciliationService(session, shop_id, cipher)
        try:
            if action == "credit":
                customer_id = None
                if len(parts) > 2 and parts[2].isdigit():
                    customer = await EngagementService(session, shop_id).find_customer_by_telegram(
                        int(parts[2])
                    )
                    customer_id = customer.id
                result = await service.credit_wallet(actor, int(parts[1]), customer_id=customer_id)
            elif action == "assign":
                result = await service.assign_to_intent(
                    actor,
                    int(parts[1]),
                    intent_id=int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else None,
                )
            elif action == "refund":
                result = await service.mark_refunded(
                    actor, int(parts[1]), note=parts[2] if len(parts) > 2 else ""
                )
            else:
                result = await service.reject(
                    actor, int(parts[1]), reason=parts[2] if len(parts) > 2 else ""
                )
            await session.commit()
        except Exception as exc:
            await session.rollback()
            await _reply(message, str(exc))
            return
    if result.customer_telegram_id and action in ("credit", "assign"):
        text = translate(
            "manual_credited",
            result.customer_language,
            amount=format_money(result.case.amount_vnd),
        )
        if result.contents:
            text += "\n" + "\n".join(
                f"<code>{html.escape(content)}</code>" for content in result.contents
            )
        try:
            await message.bot.send_message(result.customer_telegram_id, text)
        except Exception:
            logger.info("manual recon notify skipped case=%s", result.case.id)
    await _reply(message, f"case #{result.case.id} {result.case.status}")


@router.message(Command("admin_recon_credit"))
async def admin_recon_credit(message, shop_id, session_factory, cipher, settings):
    await _recon_action(message, shop_id, session_factory, cipher, settings, "credit")


@router.message(Command("admin_recon_assign"))
async def admin_recon_assign(message, shop_id, session_factory, cipher, settings):
    await _recon_action(message, shop_id, session_factory, cipher, settings, "assign")


@router.message(Command("admin_recon_refund"))
async def admin_recon_refund(message, shop_id, session_factory, cipher, settings):
    await _recon_action(message, shop_id, session_factory, cipher, settings, "refund")


@router.message(Command("admin_recon_reject"))
async def admin_recon_reject(message, shop_id, session_factory, cipher, settings):
    await _recon_action(message, shop_id, session_factory, cipher, settings, "reject")
