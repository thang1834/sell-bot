"""Inline keyboards: two-column main menu and language picker."""

from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from sell_bot.i18n import translate


def language_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text="Tiếng Việt", callback_data="setlang:vi"),
        InlineKeyboardButton(text="English", callback_data="setlang:en"),
    )
    return builder.as_markup()


def main_menu_keyboard(language: str) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.row(
        InlineKeyboardButton(text=translate("menu_buy", language), callback_data="menu:buy"),
        InlineKeyboardButton(text=translate("menu_orders", language), callback_data="menu:orders"),
    )
    builder.row(
        InlineKeyboardButton(text=translate("menu_topup", language), callback_data="menu:topup"),
        InlineKeyboardButton(
            text=translate("menu_support", language), callback_data="menu:support"
        ),
    )
    builder.row(
        InlineKeyboardButton(
            text=translate("menu_language", language), callback_data="menu:language"
        )
    )
    return builder.as_markup()
