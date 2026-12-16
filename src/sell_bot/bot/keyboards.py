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


def two_column(buttons: list[tuple[str, str]]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for index in range(0, len(buttons), 2):
        row = [
            InlineKeyboardButton(text=text, callback_data=data)
            for text, data in buttons[index : index + 2]
        ]
        builder.row(*row)
    return builder.as_markup()


def with_rows(
    buttons: list[tuple[str, str]], extra_rows: list[list[tuple[str, str]]]
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for index in range(0, len(buttons), 2):
        builder.row(
            *[
                InlineKeyboardButton(text=text, callback_data=data)
                for text, data in buttons[index : index + 2]
            ]
        )
    for row in extra_rows:
        builder.row(*[InlineKeyboardButton(text=text, callback_data=data) for text, data in row])
    return builder.as_markup()


def pagination_row(page: int, total_pages: int, prefix: str, language: str):
    row = []
    if page > 1:
        row.append((translate("btn_prev", language), f"{prefix}:{page - 1}"))
    row.append((f"{page}/{total_pages}", "noop"))
    if page < total_pages:
        row.append((translate("btn_next", language), f"{prefix}:{page + 1}"))
    return row
