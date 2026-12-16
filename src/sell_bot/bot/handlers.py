"""Phase 0 handlers: /start with per-shop language, role checks, admin probes.

Catalog, wallet and ordering handlers arrive in phase 1; menu entries answer
with a bilingual "being built" notice until then.
"""

from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from sell_bot.bot.keyboards import language_keyboard, main_menu_keyboard
from sell_bot.config import Settings
from sell_bot.db.repositories import CustomerRepository, PlatformRepository
from sell_bot.i18n import translate
from sell_bot.security.roles import Role, record_admin_action, resolve_actor

router = Router(name="phase0")


def _display_name(message: Message) -> str:
    user = message.from_user
    if user is None:
        return ""
    return " ".join(part for part in [user.first_name, user.last_name] if part)


@router.message(CommandStart())
async def handle_start(
    message: Message,
    shop_id: int | None,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    if message.from_user is None:
        return
    if shop_id is None:  # Platform admin bot.
        await message.answer(
            translate("welcome_platform", settings.default_language, name=_display_name(message))
        )
        return
    async with session_factory() as session:
        repo = CustomerRepository(session, shop_id)
        customer, _created = await repo.get_or_create(
            message.from_user.id,
            display_name=_display_name(message),
            username=message.from_user.username,
            default_language=settings.default_language,
        )
        await session.commit()
        language, chosen = customer.language, customer.language_chosen
    if not chosen:
        await message.answer(
            translate("choose_language", settings.default_language),
            reply_markup=language_keyboard(),
        )
        return
    shop_name = await _shop_name(session_factory, shop_id)
    await message.answer(
        translate("welcome", language, name=_display_name(message), shop=shop_name),
        reply_markup=main_menu_keyboard(language),
    )


async def _shop_name(session_factory: async_sessionmaker[AsyncSession], shop_id: int) -> str:
    async with session_factory() as session:
        shop = await PlatformRepository(session).get_shop(shop_id)
        return shop.name if shop else ""


@router.callback_query(F.data.startswith("setlang:"))
async def handle_set_language(
    callback: CallbackQuery,
    shop_id: int | None,
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    language = (callback.data or "setlang:vi").split(":", 1)[1]
    if language not in {"vi", "en"} or callback.from_user is None:
        await callback.answer()
        return
    if shop_id is not None:
        async with session_factory() as session:
            await CustomerRepository(session, shop_id).get_or_create(
                callback.from_user.id, display_name=callback.from_user.first_name or ""
            )
            await CustomerRepository(session, shop_id).set_language(callback.from_user.id, language)
            await session.commit()
        shop_name = await _shop_name(session_factory, shop_id)
        text = (
            translate("language_saved", language)
            + "\n"
            + translate(
                "welcome", language, name=callback.from_user.first_name or "", shop=shop_name
            )
        )
        markup = main_menu_keyboard(language)
    else:
        text = translate("language_saved", language)
        markup = None
    if callback.message is not None:
        await callback.message.edit_text(text, reply_markup=markup)
    await callback.answer()


@router.message(Command("language"))
async def handle_language(message: Message, settings: Settings) -> None:
    await message.answer(
        translate("choose_language", settings.default_language),
        reply_markup=language_keyboard(),
    )


@router.callback_query(F.data == "menu:language")
async def handle_menu_language(callback: CallbackQuery, settings: Settings) -> None:
    if callback.message is not None:
        await callback.message.edit_text(
            translate("choose_language", settings.default_language),
            reply_markup=language_keyboard(),
        )
    await callback.answer()


@router.callback_query(F.data.startswith("menu:"))
async def handle_menu_placeholder(
    callback: CallbackQuery,
    shop_id: int | None,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    language = settings.default_language
    if shop_id is not None and callback.from_user is not None:
        async with session_factory() as session:
            customer = await CustomerRepository(session, shop_id).get_by_telegram_id(
                callback.from_user.id
            )
            if customer is not None:
                language = customer.language
    await callback.answer(translate("coming_soon", language), show_alert=True)


@router.message(Command("whoami"))
async def handle_whoami(
    message: Message,
    shop_id: int | None,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    if message.from_user is None:
        return
    async with session_factory() as session:
        actor = await resolve_actor(
            session, message.from_user.id, shop_id, settings.platform_admin_ids
        )
    await message.answer(translate("your_role", settings.default_language, role=actor.role.value))


@router.message(Command("shop_info"))
async def handle_shop_info(
    message: Message,
    shop_id: int | None,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    if message.from_user is None or shop_id is None:
        return
    async with session_factory() as session:
        actor = await resolve_actor(
            session, message.from_user.id, shop_id, settings.platform_admin_ids
        )
        if not actor.has_at_least(Role.SHOP_STAFF):
            await message.answer(translate("no_permission", settings.default_language))
            return
        shop = await PlatformRepository(session).get_shop(shop_id)
        await record_admin_action(
            session, actor, "shop_info_viewed", target_type="shop", target_id=str(shop_id)
        )
        await session.commit()
    if shop is not None:
        await message.answer(
            translate("shop_info", settings.default_language, shop=shop.name, status=shop.status)
        )


@router.message(Command("platform_shops"))
async def handle_platform_shops(
    message: Message,
    shop_id: int | None,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    if message.from_user is None:
        return
    async with session_factory() as session:
        actor = await resolve_actor(
            session, message.from_user.id, shop_id, settings.platform_admin_ids
        )
        if not actor.has_at_least(Role.PLATFORM_ADMIN):
            await message.answer(translate("no_permission", settings.default_language))
            return
        count = await PlatformRepository(session).count_shops()
        await record_admin_action(session, actor, "platform_shops_viewed")
        await session.commit()
    await message.answer(translate("platform_shops", settings.default_language, count=count))
