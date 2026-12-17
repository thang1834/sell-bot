"""Phase 1 handlers: storefront, checkout, wallet, orders, shop/platform admin.

Navigation edits the live message in place; new messages are reserved for
delivery, top-up success and owner notifications. Shop identity always
comes from the receiving bot (middleware), never from callback payloads.
"""

from __future__ import annotations

import html
import json
import logging
import secrets

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, URLInputFile
from sqlalchemy.ext.asyncio import AsyncSession

from sell_bot.bot.keyboards import (
    main_menu_keyboard,
    pagination_row,
    two_column,
    with_rows,
)
from sell_bot.config import Settings
from sell_bot.crypto import SecretCipher
from sell_bot.db.repositories import CustomerRepository
from sell_bot.i18n import translate
from sell_bot.payments.adapter import PaymentAdapter
from sell_bot.payments.gas import GasPaymentAdapter
from sell_bot.payments.vcb_direct import choose_adapter
from sell_bot.security.roles import Role, resolve_actor
from sell_bot.services.catalog import CatalogService, warranty_label
from sell_bot.services.common import format_datetime_vn, format_money, utcnow
from sell_bot.services.errors import DomainError
from sell_bot.services.growth import GrowthService
from sell_bot.services.notifications import (
    ShopEvent,
    recipient_language,
    shop_member_telegram_ids,
)
from sell_bot.services.orders import CheckoutResult, OrderService, vietqr_url
from sell_bot.services.platform import PlatformService
from sell_bot.services.wallet import WalletService

logger = logging.getLogger(__name__)
router = Router(name="phase1")


class Flow(StatesGroup):
    search = State()
    topup_amount = State()
    import_stock = State()
    manual_delivery = State()


async def _customer(session: AsyncSession, shop_id: int, user) -> tuple[int, str]:
    repo = CustomerRepository(session, shop_id)
    customer, _ = await repo.get_or_create(
        user.id, display_name=user.first_name or "", username=user.username
    )
    return customer.id, customer.language


async def _notify_owners(bot: Bot, session: AsyncSession, events: list[ShopEvent]) -> None:
    for event in events:
        for telegram_id in await shop_member_telegram_ids(session, event.shop_id):
            try:
                language = await recipient_language(session, event.shop_id, telegram_id)
                await bot.send_message(telegram_id, html.escape(event.render(language)))
            except Exception:  # owner may not have started the shop bot yet
                logger.info("owner notify skipped shop=%s user=%s", event.shop_id, telegram_id)


def _delivery_text(result: CheckoutResult, language: str) -> str:
    order = result.order
    warranty = "-"
    if result.deliveries and result.deliveries[0].warranty_expires_at:
        warranty = format_datetime_vn(result.deliveries[0].warranty_expires_at)
    lines = [
        translate(
            "delivered_title",
            language,
            order=order.id,
            product="",
            variant="",
            warranty=warranty,
        )
    ]
    lines += [f"<code>{html.escape(content)}</code>" for content in result.contents]
    return "\n".join(lines)


async def _send_result(
    bot: Bot,
    chat_id: int,
    result: CheckoutResult,
    language: str,
    session: AsyncSession,
) -> None:
    if result.contents:
        await bot.send_message(chat_id, _delivery_text(result, language))
    elif result.order is not None and result.order.status == "awaiting_delivery":
        await bot.send_message(
            chat_id, translate("awaiting_delivery", language, order=result.order.id)
        )
    await _notify_owners(bot, session, result.events)


# -- Storefront ---------------------------------------------------------------


async def _show_categories(message: Message, shop_id: int, session_factory, cipher) -> None:
    async with session_factory() as session:
        _cid, language = await _customer(session, shop_id, message.from_user)
        catalog = CatalogService(session, shop_id, cipher)
        categories = await catalog.list_categories()
        await session.commit()
    if not categories:
        await message.edit_text(
            translate("no_categories", language),
            reply_markup=two_column([(translate("btn_home", language), "home")]),
        )
        return
    buttons = [(c.name, f"cat:{c.id}:1") for c in categories]
    await message.edit_text(
        translate("categories_title", language),
        reply_markup=with_rows(
            buttons,
            [
                [
                    (translate("btn_search", language), "search"),
                    (translate("btn_home", language), "home"),
                ]
            ],
        ),
    )


@router.callback_query(F.data == "menu:buy")
async def handle_buy(callback, shop_id, session_factory, cipher: SecretCipher):
    if shop_id is None or callback.message is None:
        await callback.answer()
        return
    await _show_categories(callback.message, shop_id, session_factory, cipher)
    await callback.answer()


@router.callback_query(F.data == "home")
async def handle_home(callback, shop_id, session_factory, settings: Settings):
    language = settings.default_language
    if shop_id is not None:
        async with session_factory() as session:
            _cid, language = await _customer(session, shop_id, callback.from_user)
            await session.commit()
    if callback.message is not None:
        await callback.message.edit_text(
            translate("welcome", language, name=callback.from_user.first_name or "", shop=""),
            reply_markup=main_menu_keyboard(language),
        )
    await callback.answer()


@router.callback_query(F.data.startswith("cat:"))
async def handle_category(callback, shop_id, session_factory, cipher: SecretCipher):
    if shop_id is None or callback.message is None:
        await callback.answer()
        return
    parts = callback.data.split(":")
    category_id, page = int(parts[1]), int(parts[2])
    in_stock_only = len(parts) > 3 and parts[3] == "stock"
    async with session_factory() as session:
        _cid, language = await _customer(session, shop_id, callback.from_user)
        catalog = CatalogService(session, shop_id, cipher)
        category = await catalog.get_category(category_id)
        result = await catalog.browse_products(
            category_id=category_id, page=page, in_stock_only=in_stock_only
        )
        await session.commit()
    buttons = []
    for card in result.items:
        price = format_money(card.min_price_vnd or 0)
        suffix = "" if card.in_stock else f" · {translate('out_of_stock', language)}"
        buttons.append((f"{card.product.name} · {price}{suffix}", f"prod:{card.product.id}"))
    prefix = f"cat:{category_id}" + (":stock" if in_stock_only else "")
    # Pagination callbacks keep the cat:<id>:<page> shape.
    page_row = []
    if result.page > 1:
        page_row.append(
            (
                translate("btn_prev", language),
                f"cat:{category_id}:{result.page - 1}" + (":stock" if in_stock_only else ""),
            )
        )
    page_row.append((f"{result.page}/{result.total_pages}", "noop"))
    if result.page < result.total_pages:
        page_row.append(
            (
                translate("btn_next", language),
                f"cat:{category_id}:{result.page + 1}" + (":stock" if in_stock_only else ""),
            )
        )
    _ = prefix
    text = translate(
        "products_title",
        language,
        category=html.escape(category.name),
        page=result.page,
        pages=result.total_pages,
    )
    if not result.items:
        text += "\n" + translate("no_products", language)
    await callback.message.edit_text(
        text,
        reply_markup=with_rows(
            buttons,
            [
                page_row,
                [
                    (translate("btn_in_stock", language), f"cat:{category_id}:1:stock"),
                    (translate("btn_search", language), "search"),
                ],
                [
                    (translate("btn_back", language), "menu:buy"),
                    (translate("btn_home", language), "home"),
                ],
            ],
        ),
    )
    await callback.answer()


@router.callback_query(F.data == "search")
async def handle_search(callback, state: FSMContext, settings: Settings):
    await state.set_state(Flow.search)
    if callback.message is not None:
        await callback.message.edit_text(translate("search_prompt", settings.default_language))
    await callback.answer()


@router.message(Flow.search)
async def handle_search_text(message, state: FSMContext, shop_id, session_factory, cipher):
    await state.clear()
    if shop_id is None:
        return
    async with session_factory() as session:
        _cid, language = await _customer(session, shop_id, message.from_user)
        catalog = CatalogService(session, shop_id, cipher)
        result = await catalog.browse_products(query=message.text or "")
        await session.commit()
    buttons = [
        (
            f"{card.product.name} · {format_money(card.min_price_vnd or 0)}",
            f"prod:{card.product.id}",
        )
        for card in result.items
    ]
    await message.answer(
        translate(
            "products_title",
            language,
            category=html.escape(message.text or ""),
            page=result.page,
            pages=result.total_pages,
        ),
        reply_markup=with_rows(
            buttons,
            [
                [
                    (translate("btn_back", language), "menu:buy"),
                    (translate("btn_home", language), "home"),
                ]
            ],
        ),
    )


@router.callback_query(F.data.startswith("prod:"))
async def handle_product(callback, shop_id, session_factory, cipher: SecretCipher):
    if shop_id is None or callback.message is None:
        await callback.answer()
        return
    product_id = int(callback.data.split(":")[1])
    async with session_factory() as session:
        _cid, language = await _customer(session, shop_id, callback.from_user)
        catalog = CatalogService(session, shop_id, cipher)
        try:
            card = await catalog.product_card(product_id)
        except DomainError:
            await callback.answer(translate("no_products", language), show_alert=True)
            return
        await session.commit()
    lines = [f"<b>{html.escape(card.product.name)}</b>"]
    if card.product.description:
        lines.append(html.escape(card.product.description))
    lines.append(translate("choose_variant", language))
    buttons = []
    for variant in card.variants:
        stock = card.stock_by_variant[variant.id]
        stock_text = (
            translate("manual_delivery", language)
            if stock is None
            else translate("in_stock_count", language, count=stock)
            if stock > 0
            else translate("out_of_stock", language)
        )
        label = " ".join(p for p in [variant.duration_label, variant.label] if p)
        buttons.append(
            (
                f"{label} {warranty_label(variant)} · "
                f"{format_money(variant.price_vnd)} · {stock_text}",
                f"var:{variant.id}",
            )
        )
    await callback.message.edit_text(
        "\n".join(lines),
        reply_markup=with_rows(
            buttons,
            [
                [
                    (translate("btn_back", language), f"cat:{card.product.category_id}:1"),
                    (translate("btn_home", language), "home"),
                ]
            ],
        ),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("var:"))
async def handle_variant(callback, shop_id, session_factory, cipher: SecretCipher):
    if shop_id is None or callback.message is None:
        await callback.answer()
        return
    variant_id = int(callback.data.split(":")[1])
    async with session_factory() as session:
        _cid, language = await _customer(session, shop_id, callback.from_user)
        catalog = CatalogService(session, shop_id, cipher)
        variant = await catalog.get_variant(variant_id)
        product = await catalog.get_product(variant.product_id)
        stock = (
            None if variant.delivery_kind == "manual" else await catalog.available_stock(variant_id)
        )
        flash = await GrowthService(session, shop_id).active_flash_sale(variant_id)
        await session.commit()
    if stock is not None and stock <= 0:
        await callback.message.edit_text(
            f"<b>{html.escape(product.name)}</b> — {translate('out_of_stock', language)}",
            reply_markup=with_rows(
                [],
                [
                    [(translate("btn_stock_alert", language), f"stockalert:{variant_id}")],
                    [
                        (translate("btn_back", language), f"prod:{product.id}"),
                        (translate("btn_home", language), "home"),
                    ],
                ],
            ),
        )
        await callback.answer()
        return
    max_qty = variant.max_qty_per_order if stock is None else min(stock, variant.max_qty_per_order)
    buttons = [(str(n), f"qty:{variant_id}:{n}") for n in range(1, min(max_qty, 10) + 1)]
    label = " ".join(p for p in [variant.duration_label, variant.label] if p)
    delivery = translate(
        "manual_delivery" if variant.delivery_kind == "manual" else "auto_delivery", language
    )
    text = (
        f"<b>{html.escape(product.name)}</b> — {html.escape(label)} "
        f"{warranty_label(variant)}\n"
        f"{format_money(flash.unit_price_vnd if flash else variant.price_vnd)}"
        + (
            " " + translate("flash_remaining_label", language, remaining=flash.remaining_units)
            if flash
            else ""
        )
        + f" · {delivery}\n"
        + translate("choose_qty", language)
    )
    await callback.message.edit_text(
        text,
        reply_markup=with_rows(
            buttons,
            [
                [
                    (translate("btn_back", language), f"prod:{product.id}"),
                    (translate("btn_home", language), "home"),
                ]
            ],
        ),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("qty:"))
async def handle_qty(callback, shop_id, session_factory, cipher: SecretCipher):
    if shop_id is None or callback.message is None:
        await callback.answer()
        return
    _action, variant_id, qty = callback.data.split(":")
    variant_id, qty = int(variant_id), int(qty)
    async with session_factory() as session:
        customer_id, language = await _customer(session, shop_id, callback.from_user)
        catalog = CatalogService(session, shop_id, cipher)
        variant = await catalog.get_variant(variant_id)
        product = await catalog.get_product(variant.product_id)
        balance = await WalletService(session, shop_id).balance(customer_id)
        growth = GrowthService(session, shop_id)
        flash = await growth.active_flash_sale(variant_id)
        loyalty = await growth.loyalty_status(customer_id)
        growth_config = await growth.config()
        await session.commit()
    unit_price = flash.unit_price_vnd if flash else variant.price_vnd
    total = unit_price * qty
    total -= total * loyalty.discount_percent // 100
    nonce = secrets.token_hex(4)
    label = " ".join(p for p in [variant.duration_label, variant.label] if p)
    text = translate(
        "confirm_title",
        language,
        product=html.escape(product.name),
        variant=html.escape(label),
        qty=qty,
        price=format_money(unit_price),
        total=format_money(total),
        balance=format_money(balance),
        after=format_money(balance - total),
    )
    if balance < total:
        text += "\n" + translate("insufficient_balance", language)
    rows = []
    if balance >= total:
        rows.append([(translate("btn_pay_wallet", language), f"buyw:{variant_id}:{qty}:{nonce}")])
    rows.append([(translate("btn_pay_qr", language), f"buyq:{variant_id}:{qty}:{nonce}")])
    if growth_config.stars_enabled:
        rows.append(
            [(translate("btn_pay_stars", language), f"buystars:{variant_id}:{qty}:{nonce}")]
        )
    rows.append([(translate("btn_promo", language), f"promo:ask:{variant_id}:{qty}")])
    rows.append(
        [
            (translate("btn_back", language), f"prod:{product.id}"),
            (translate("btn_cancel", language), "home"),
        ]
    )
    await callback.message.edit_text(text, reply_markup=with_rows([], rows))
    await callback.answer()


async def _checkout(
    callback, shop_id, session_factory, cipher, settings, *, method: str, state=None
):
    if shop_id is None or callback.message is None:
        await callback.answer()
        return
    _action, variant_id, qty, nonce = callback.data.split(":")
    promo_code = None
    if state is not None:
        promo_code = (await state.get_data()).get("promo_code")
        await state.clear()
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
            if method == "wallet":
                result = await orders.buy_with_wallet(
                    customer_id,
                    int(variant_id),
                    int(qty),
                    idempotency_key=f"tg:{customer_id}:{nonce}",
                    promo_code=promo_code,
                )
            else:
                result = await orders.buy_with_transfer(
                    customer_id,
                    int(variant_id),
                    int(qty),
                    idempotency_key=f"tg:{customer_id}:{nonce}",
                    promo_code=promo_code,
                )
            await session.commit()
        except DomainError as exc:
            await session.rollback()
            await callback.answer(
                translate("error_generic", language, detail=str(exc)), show_alert=True
            )
            return
        if method == "transfer" and result.intent is not None:
            config = await orders.payment_config()
            intent = result.intent
            minutes = (
                max(
                    0,
                    int((intent.expires_at - utcnow().replace(tzinfo=None)).total_seconds() // 60),
                )
                if intent.expires_at.tzinfo is None
                else max(0, int((intent.expires_at - utcnow()).total_seconds() // 60))
            )
            caption = translate(
                "pay_qr_title",
                language,
                amount=format_money(intent.amount_vnd),
                code=intent.code,
                expires=format_datetime_vn(intent.expires_at),
                minutes=minutes,
            )
            await callback.message.answer_photo(
                URLInputFile(vietqr_url(config, intent.amount_vnd, intent.code)),
                caption=caption,
                reply_markup=with_rows(
                    [],
                    [
                        [(translate("btn_check_payment", language), f"check:{intent.id}")],
                        [(translate("btn_cancel", language), f"cancelord:{result.order.id}")],
                    ],
                ),
            )
        else:
            await _send_result(callback.bot, callback.message.chat.id, result, language, session)
    await callback.answer()


@router.callback_query(F.data.startswith("buyw:"))
async def handle_buy_wallet(callback, shop_id, session_factory, cipher, settings, state=None):
    await _checkout(
        callback, shop_id, session_factory, cipher, settings, method="wallet", state=state
    )


@router.callback_query(F.data.startswith("buyq:"))
async def handle_buy_qr(callback, shop_id, session_factory, cipher, settings, state=None):
    await _checkout(
        callback, shop_id, session_factory, cipher, settings, method="transfer", state=state
    )


@router.callback_query(F.data.startswith("check:"))
async def handle_check_payment(
    callback,
    shop_id,
    session_factory,
    cipher,
    settings,
    payment_adapter: PaymentAdapter | None = None,
):
    if shop_id is None or callback.message is None:
        await callback.answer()
        return
    intent_id = int(callback.data.split(":")[1])
    adapter = payment_adapter or GasPaymentAdapter()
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
            chosen = await choose_adapter(session, shop_id, cipher, settings, adapter)
            result = await orders.reconcile_intent(intent_id, chosen)
            await session.commit()
        except Exception:
            await session.rollback()
            logger.exception("payment check failed shop=%s intent=%s", shop_id, intent_id)
            result = None
        if result is None:
            await callback.answer(translate("payment_not_found", language), show_alert=True)
            return
        if result.intent is not None and result.intent.kind == "topup":
            balance = await WalletService(session, shop_id).balance(customer_id)
            await callback.message.answer(
                translate(
                    "topup_success",
                    language,
                    amount=format_money(result.intent.amount_vnd),
                    balance=format_money(balance),
                )
            )
            await _notify_owners(callback.bot, session, result.events)
        else:
            await _send_result(callback.bot, callback.message.chat.id, result, language, session)
    await callback.answer()


@router.callback_query(F.data.startswith("cancelord:"))
async def handle_cancel_order(callback, shop_id, session_factory, cipher, settings):
    if shop_id is None or callback.message is None:
        await callback.answer()
        return
    order_id = int(callback.data.split(":")[1])
    async with session_factory() as session:
        customer_id, language = await _customer(session, shop_id, callback.from_user)
        orders = OrderService(session, shop_id, cipher)
        try:
            await orders.cancel_pending_order(customer_id, order_id)
            await session.commit()
        except DomainError as exc:
            await session.rollback()
            await callback.answer(str(exc), show_alert=True)
            return
    await callback.message.answer(translate("cancelled", language))
    await callback.answer()


# -- Wallet / top-up ------------------------------------------------------------


@router.callback_query(F.data == "menu:topup")
async def handle_topup_menu(callback, shop_id, session_factory, settings):
    if shop_id is None or callback.message is None:
        await callback.answer()
        return
    async with session_factory() as session:
        customer_id, language = await _customer(session, shop_id, callback.from_user)
        balance = await WalletService(session, shop_id).balance(customer_id)
        await session.commit()
    buttons = [
        (format_money(amount), f"topup:{amount}") for amount in (50000, 100000, 200000, 500000)
    ]
    await callback.message.edit_text(
        translate("topup_title", language, balance=format_money(balance)),
        reply_markup=with_rows(buttons, [[(translate("btn_home", language), "home")]]),
    )
    await callback.answer()


async def _send_topup_qr(
    message: Message, shop_id, session_factory, cipher, settings, amount: int, user
) -> None:
    async with session_factory() as session:
        customer_id, language = await _customer(session, shop_id, user)
        orders = OrderService(
            session,
            shop_id,
            cipher,
            payment_ttl_minutes=settings.payment_intent_ttl_minutes,
        )
        try:
            intent = await orders.create_topup_intent(customer_id, amount)
            config = await orders.payment_config()
            await session.commit()
        except DomainError as exc:
            await session.rollback()
            await message.answer(translate("error_generic", language, detail=str(exc)))
            return
    caption = translate(
        "pay_qr_title",
        language,
        amount=format_money(intent.amount_vnd),
        code=intent.code,
        expires=format_datetime_vn(intent.expires_at),
        minutes=settings.payment_intent_ttl_minutes,
    )
    await message.answer_photo(
        URLInputFile(vietqr_url(config, intent.amount_vnd, intent.code)),
        caption=caption,
        reply_markup=with_rows(
            [], [[(translate("btn_check_payment", language), f"check:{intent.id}")]]
        ),
    )


@router.callback_query(F.data.startswith("topup:"))
async def handle_topup_amount(callback, shop_id, session_factory, cipher, settings):
    if shop_id is None or callback.message is None:
        await callback.answer()
        return
    amount = int(callback.data.split(":")[1])
    await _send_topup_qr(
        callback.message,
        shop_id,
        session_factory,
        cipher,
        settings,
        amount,
        callback.from_user,
    )
    await callback.answer()


@router.message(Command("nap"))
async def handle_nap(message, shop_id, session_factory, cipher, settings):
    if shop_id is None:
        return
    parts = (message.text or "").split()
    if len(parts) < 2 or not parts[1].isdigit():
        await message.answer(translate("invalid_amount", settings.default_language))
        return
    await _send_topup_qr(
        message,
        shop_id,
        session_factory,
        cipher,
        settings,
        int(parts[1]),
        message.from_user,
    )


@router.message(Command("wallet"))
async def handle_wallet(message, shop_id, session_factory, settings):
    if shop_id is None:
        return
    async with session_factory() as session:
        customer_id, language = await _customer(session, shop_id, message.from_user)
        balance = await WalletService(session, shop_id).balance(customer_id)
        await session.commit()
    await message.answer(translate("wallet_title", language, balance=format_money(balance)))


# -- Orders ---------------------------------------------------------------------


@router.callback_query(F.data == "menu:orders")
async def handle_orders_menu(callback, shop_id, session_factory, cipher, settings):
    await _show_orders(callback, shop_id, session_factory, cipher, page=1)


@router.callback_query(F.data.startswith("orders:"))
async def handle_orders_page(callback, shop_id, session_factory, cipher, settings):
    await _show_orders(
        callback, shop_id, session_factory, cipher, page=int(callback.data.split(":")[1])
    )


async def _show_orders(callback, shop_id, session_factory, cipher, *, page: int):
    if shop_id is None or callback.message is None:
        await callback.answer()
        return
    async with session_factory() as session:
        customer_id, language = await _customer(session, shop_id, callback.from_user)
        orders = OrderService(session, shop_id, cipher)
        rows, total = await orders.my_orders(customer_id, page=page)
        await session.commit()
    total_pages = max(1, (total + 7) // 8)
    buttons = [
        (f"#{order.id} · {format_money(order.total_vnd)} · {order.status}", f"order:{order.id}")
        for order in rows
    ]
    text = translate("orders_title", language, page=page, pages=total_pages)
    if not rows:
        text += "\n" + translate("no_orders", language)
    await callback.message.edit_text(
        text,
        reply_markup=with_rows(
            buttons,
            [
                pagination_row(page, total_pages, "orders", language),
                [(translate("btn_home", language), "home")],
            ],
        ),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("order:"))
async def handle_order_detail(callback, shop_id, session_factory, cipher, settings):
    if shop_id is None or callback.message is None:
        await callback.answer()
        return
    order_id = int(callback.data.split(":")[1])
    async with session_factory() as session:
        customer_id, language = await _customer(session, shop_id, callback.from_user)
        orders = OrderService(session, shop_id, cipher)
        try:
            detail = await orders.order_detail(customer_id, order_id)
        except DomainError:
            await callback.answer(translate("no_orders", language), show_alert=True)
            return
        await session.commit()
    item = detail.items[0] if detail.items else None
    warranty = "-"
    if detail.deliveries and detail.deliveries[0].warranty_expires_at:
        warranty = format_datetime_vn(detail.deliveries[0].warranty_expires_at)
    lines = [
        translate(
            "order_detail",
            language,
            order=detail.order.id,
            product=html.escape(item.product_name if item else ""),
            variant=html.escape(item.variant_label if item else ""),
            qty=item.qty if item else 0,
            total=format_money(detail.order.total_vnd),
            status=detail.order.status,
            warranty=warranty,
        )
    ]
    lines += [f"<code>{html.escape(content)}</code>" for content in detail.contents]
    ticket_buttons = [
        (translate("btn_ticket", language), f"ticket:new:{delivery.id}")
        for delivery in detail.deliveries
        if delivery.status == "delivered"
    ]
    await callback.message.edit_text(
        "\n".join(lines),
        reply_markup=with_rows(
            ticket_buttons,
            [
                [
                    (translate("btn_back", language), "orders:1"),
                    (translate("btn_home", language), "home"),
                ]
            ],
        ),
    )
    await callback.answer()


@router.callback_query(F.data == "menu:support")
async def handle_support(callback, settings: Settings):
    if callback.message is not None:
        await callback.message.edit_text(
            translate("support_title", settings.default_language),
            reply_markup=with_rows(
                [],
                [
                    [
                        (translate("menu_orders", settings.default_language), "orders:1"),
                        (translate("btn_home", settings.default_language), "home"),
                    ]
                ],
            ),
        )
    await callback.answer()


@router.callback_query(F.data == "noop")
async def handle_noop(callback):
    await callback.answer()


# -- Shop admin commands ----------------------------------------------------------


async def _actor(session, message, shop_id, settings):
    return await resolve_actor(session, message.from_user.id, shop_id, settings.platform_admin_ids)


@router.message(Command("admin_add_category"))
async def admin_add_category(message, shop_id, session_factory, cipher, settings):
    if shop_id is None:
        return
    name = (message.text or "").split(maxsplit=1)
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            category = await CatalogService(session, shop_id, cipher).create_category(
                actor, name[1] if len(name) > 1 else ""
            )
            await session.commit()
            text = translate(
                "done", settings.default_language, detail=f"category #{category.id} {category.name}"
            )
        except Exception as exc:
            await session.rollback()
            text = translate("error_generic", settings.default_language, detail=str(exc))
    await message.answer(html.escape(text))


@router.message(Command("admin_add_product"))
async def admin_add_product(message, shop_id, session_factory, cipher, settings):
    """Usage: /admin_add_product <category_id> <name>"""
    if shop_id is None:
        return
    parts = (message.text or "").split(maxsplit=2)
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            product = await CatalogService(session, shop_id, cipher).create_product(
                actor, int(parts[1]), parts[2]
            )
            await session.commit()
            text = f"product #{product.id} {product.name}"
        except Exception as exc:
            await session.rollback()
            text = str(exc)
    await message.answer(html.escape(text))


@router.message(Command("admin_add_variant"))
async def admin_add_variant(message, shop_id, session_factory, cipher, settings):
    """Usage: /admin_add_variant <product> <price> <days> <warranty> <delivery> [label]"""
    if shop_id is None:
        return
    parts = (message.text or "").split(maxsplit=6)
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            variant = await CatalogService(session, shop_id, cipher).create_variant(
                actor,
                int(parts[1]),
                price_vnd=int(parts[2]),
                duration_days=int(parts[3]) or None,
                warranty_kind=parts[4],
                delivery_kind=parts[5],
                label=parts[6] if len(parts) > 6 else "",
                duration_label=f"{parts[3]}d",
            )
            await session.commit()
            text = f"variant #{variant.id} {format_money(variant.price_vnd)}"
        except Exception as exc:
            await session.rollback()
            text = str(exc)
    await message.answer(html.escape(text))


@router.message(Command("admin_import_stock"))
async def admin_import_stock_start(message, state: FSMContext, shop_id, settings):
    """Usage: /admin_import_stock <variant_id>, then send one stock item per line."""
    if shop_id is None:
        return
    parts = (message.text or "").split()
    if len(parts) < 2 or not parts[1].isdigit():
        await message.answer(
            translate(
                "usage_generic",
                settings.default_language,
                usage="/admin_import_stock &lt;variant_id&gt;",
            )
        )
        return
    await state.set_state(Flow.import_stock)
    await state.update_data(variant_id=int(parts[1]))
    await message.answer(translate("admin_send_stock", settings.default_language))


@router.message(Flow.import_stock)
async def admin_import_stock_lines(
    message, state: FSMContext, shop_id, session_factory, cipher, settings
):
    data = await state.get_data()
    await state.clear()
    if shop_id is None:
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        try:
            result = await CatalogService(session, shop_id, cipher).import_stock(
                actor, int(data["variant_id"]), (message.text or "").splitlines()
            )
            alert_customers = []
            if result.added > 0:
                from sell_bot.services.engagement import EngagementService

                alert_customers = await EngagementService(
                    session, shop_id
                ).claim_stock_alert_recipients(int(data["variant_id"]))
            await session.commit()
            for alert_customer in alert_customers:
                try:
                    await message.bot.send_message(
                        alert_customer.telegram_user_id,
                        translate("stock_back", alert_customer.language, shop=str(shop_id)),
                    )
                except Exception:
                    logger.info("stock alert notify skipped shop=%s", shop_id)
            text = f"added={result.added} duplicates={result.duplicates} blank={result.blank}"
        except Exception as exc:
            await session.rollback()
            text = str(exc)
    await message.answer(html.escape(text))


@router.message(Command("admin_stock"))
async def admin_stock(message, shop_id, session_factory, cipher, settings):
    if shop_id is None:
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        if not actor.has_at_least(Role.SHOP_STAFF):
            await message.answer(translate("admin_only", settings.default_language))
            return
        counts = await CatalogService(session, shop_id, cipher).stock_counts()
        await session.commit()
    lines = [f"variant #{variant_id}: {count}" for variant_id, count in sorted(counts.items())]
    await message.answer(html.escape("\n".join(lines) or "stock empty"))


@router.message(Command("admin_queue"))
async def admin_queue(message, shop_id, session_factory, cipher, settings):
    if shop_id is None:
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        if not actor.has_at_least(Role.SHOP_STAFF):
            await message.answer(translate("admin_only", settings.default_language))
            return
        orders = await OrderService(session, shop_id, cipher).awaiting_delivery_orders()
        await session.commit()
    buttons = [
        (f"#{order.id} · {format_money(order.total_vnd)}", f"adm_deliver:{order.id}")
        for order in orders
    ]
    await message.answer(
        translate(
            "admin_queue_title" if orders else "admin_queue_empty", settings.default_language
        ),
        reply_markup=with_rows(buttons, []),
    )


@router.callback_query(F.data.startswith("adm_deliver:"))
async def admin_deliver_start(callback, state: FSMContext, shop_id, settings):
    await state.set_state(Flow.manual_delivery)
    await state.update_data(order_id=int(callback.data.split(":")[1]))
    if callback.message is not None:
        await callback.message.answer(translate("admin_send_delivery", settings.default_language))
    await callback.answer()


@router.message(Flow.manual_delivery)
async def admin_deliver_lines(
    message, state: FSMContext, shop_id, session_factory, cipher, settings
):
    data = await state.get_data()
    await state.clear()
    if shop_id is None:
        return
    async with session_factory() as session:
        actor = await _actor(session, message, shop_id, settings)
        orders = OrderService(session, shop_id, cipher)
        try:
            result = await orders.deliver_manually(
                actor, int(data["order_id"]), (message.text or "").splitlines()
            )
            customer_id = result.order.customer_id
            from sell_bot.db.models import Customer

            customer = await session.get(Customer, customer_id)
            await session.commit()
        except Exception as exc:
            await session.rollback()
            await message.answer(html.escape(str(exc)))
            return
        if customer is not None:
            try:
                await message.bot.send_message(
                    customer.telegram_user_id,
                    _delivery_text(result, customer.language),
                )
            except Exception:
                logger.info("manual delivery notify skipped order=%s", result.order.id)
    await message.answer(
        translate("done", settings.default_language, detail=f"order #{result.order.id} delivered")
    )


# -- Platform admin commands -------------------------------------------------------


async def _platform_actor(session, message, settings):
    return await resolve_actor(session, message.from_user.id, None, settings.platform_admin_ids)


@router.message(Command("platform_create_plan"))
async def platform_create_plan(message, session_factory, cipher, settings):
    """Usage: /platform_create_plan <name> <price_vnd> <limits_json>"""
    parts = (message.text or "").split(maxsplit=3)
    async with session_factory() as session:
        actor = await _platform_actor(session, message, settings)
        try:
            limits = json.loads(parts[3]) if len(parts) > 3 else {}
            plan = await PlatformService(session, cipher).create_plan(
                actor, parts[1], int(parts[2]), limits
            )
            await session.commit()
            text = f"plan #{plan.id} {plan.name}"
        except Exception as exc:
            await session.rollback()
            text = str(exc)
    await message.answer(html.escape(text))


@router.message(Command("platform_create_shop"))
async def platform_create_shop(message, session_factory, cipher, settings):
    """Usage: /platform_create_shop <slug> <owner_telegram_id> <plan_id> <name...>"""
    parts = (message.text or "").split(maxsplit=4)
    async with session_factory() as session:
        actor = await _platform_actor(session, message, settings)
        try:
            shop = await PlatformService(session, cipher).create_shop(
                actor,
                slug=parts[1],
                owner_telegram_id=int(parts[2]),
                plan_id=int(parts[3]) or None,
                name=parts[4] if len(parts) > 4 else parts[1],
            )
            await session.commit()
            text = f"shop #{shop.id} {shop.slug} status={shop.status}"
        except Exception as exc:
            await session.rollback()
            text = str(exc)
    await message.answer(html.escape(text))


@router.message(Command("platform_lock_shop"))
async def platform_lock_shop(message, session_factory, cipher, settings):
    await _platform_lock(message, session_factory, cipher, settings, locked=True)


@router.message(Command("platform_unlock_shop"))
async def platform_unlock_shop(message, session_factory, cipher, settings):
    await _platform_lock(message, session_factory, cipher, settings, locked=False)


async def _platform_lock(message, session_factory, cipher, settings, *, locked: bool):
    parts = (message.text or "").split()
    async with session_factory() as session:
        actor = await _platform_actor(session, message, settings)
        try:
            shop = await PlatformService(session, cipher).set_shop_locked(
                actor, int(parts[1]), locked
            )
            await session.commit()
            text = f"shop #{shop.id} status={shop.status}"
        except Exception as exc:
            await session.rollback()
            text = str(exc)
    await message.answer(html.escape(text))


@router.message(Command("platform_assign_plan"))
async def platform_assign_plan(message, session_factory, cipher, settings):
    """Usage: /platform_assign_plan <shop_id> <plan_id> <days>"""
    parts = (message.text or "").split()
    async with session_factory() as session:
        actor = await _platform_actor(session, message, settings)
        try:
            shop = await PlatformService(session, cipher).assign_plan(
                actor, int(parts[1]), int(parts[2]), int(parts[3])
            )
            await session.commit()
            text = f"shop #{shop.id} plan_expires_at={shop.plan_expires_at}"
        except Exception as exc:
            await session.rollback()
            text = str(exc)
    await message.answer(html.escape(text))


@router.message(Command("onboard_bot"))
async def onboard_bot(message, session_factory, cipher, settings):
    """Usage: /onboard_bot <shop_id> <bot_token> (message is deleted)."""
    parts = (message.text or "").split(maxsplit=2)
    try:
        await message.delete()
    except Exception:
        pass
    async with session_factory() as session:
        actor = await _platform_actor(session, message, settings)
        try:
            shop_bot = await PlatformService(session, cipher).attach_bot_token(
                actor, int(parts[1]), parts[2]
            )
            await session.commit()
            text = f"bot @{shop_bot.username} attached to shop #{parts[1]}"
        except Exception as exc:
            await session.rollback()
            text = str(exc)
    await message.answer(html.escape(text))


@router.message(Command("onboard_payment"))
async def onboard_payment(message, session_factory, cipher, settings):
    """Usage: /onboard_payment <shop_id> <bank> <account> <gas_url> <secret> <name...>"""
    parts = (message.text or "").split(maxsplit=6)
    try:
        await message.delete()
    except Exception:
        pass
    async with session_factory() as session:
        actor = await _platform_actor(session, message, settings)
        try:
            await PlatformService(session, cipher).set_payment_config(
                actor,
                int(parts[1]),
                bank_code=parts[2],
                account_no=parts[3],
                gas_endpoint=parts[4],
                gas_shared_secret=parts[5],
                account_name=parts[6] if len(parts) > 6 else "",
            )
            await session.commit()
            text = f"payment configured for shop #{parts[1]}"
        except Exception as exc:
            await session.rollback()
            text = str(exc)
    await message.answer(html.escape(text))


@router.message(Command("shop_open"))
async def shop_open(message, session_factory, cipher, settings):
    """Usage: /shop_open <shop_id>"""
    parts = (message.text or "").split()
    async with session_factory() as session:
        actor = await _platform_actor(session, message, settings)
        try:
            shop = await PlatformService(session, cipher).open_shop(actor, int(parts[1]))
            await session.commit()
            text = f"shop #{shop.id} is_open={shop.is_open}"
        except Exception as exc:
            await session.rollback()
            text = str(exc)
    await message.answer(html.escape(text))


@router.message(Command("shop_status"))
async def shop_status(message, session_factory, cipher, settings):
    """Usage: /shop_status <shop_id>"""
    parts = (message.text or "").split()
    async with session_factory() as session:
        actor = await _platform_actor(session, message, settings)
        try:
            actor.require(Role.PLATFORM_ADMIN)
            status = await PlatformService(session, cipher).onboarding_status(int(parts[1]))
            text = json.dumps(status)
        except Exception as exc:
            text = str(exc)
    await message.answer(html.escape(text))
