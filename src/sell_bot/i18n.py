"""User-facing strings in Vietnamese and English, kept apart from logic."""

from __future__ import annotations

STRINGS: dict[str, dict[str, str]] = {
    "choose_language": {
        "vi": "Chào bạn! Vui lòng chọn ngôn ngữ.",
        "en": "Hello! Please choose your language.",
    },
    "welcome": {
        "vi": "Chào {name}, chào mừng bạn đến với {shop}.",
        "en": "Hi {name}, welcome to {shop}.",
    },
    "welcome_platform": {
        "vi": "Chào {name}, đây là bot quản trị nền tảng sell-bot.",
        "en": "Hi {name}, this is the sell-bot platform admin bot.",
    },
    "menu_buy": {"vi": "Mua hàng", "en": "Shop"},
    "menu_orders": {"vi": "Đơn hàng của tôi", "en": "My orders"},
    "menu_topup": {"vi": "Nạp tiền", "en": "Top up"},
    "menu_support": {"vi": "Bảo hành/Hỗ trợ", "en": "Warranty/Support"},
    "menu_language": {"vi": "Ngôn ngữ", "en": "Language"},
    "coming_soon": {
        "vi": "Tính năng này đang được triển khai, mời bạn quay lại sau.",
        "en": "This feature is being built, please come back soon.",
    },
    "language_saved": {"vi": "Đã lưu ngôn ngữ Tiếng Việt.", "en": "Language saved: English."},
    "rate_limited": {
        "vi": "Bạn thao tác hơi nhanh, vui lòng thử lại sau ít giây.",
        "en": "You are going a bit fast, please try again in a few seconds.",
    },
    "no_permission": {
        "vi": "Bạn không có quyền thực hiện thao tác này.",
        "en": "You do not have permission to do that.",
    },
    "your_role": {"vi": "Vai trò của bạn: {role}", "en": "Your role: {role}"},
    "shop_info": {
        "vi": "Shop: {shop}\nTrạng thái: {status}",
        "en": "Shop: {shop}\nStatus: {status}",
    },
    "platform_shops": {
        "vi": "Tổng số shop trên nền tảng: {count}",
        "en": "Total shops on the platform: {count}",
    },
    "unknown_shop_bot": {
        "vi": "Bot này chưa được gắn với shop nào đang hoạt động.",
        "en": "This bot is not linked to any active shop.",
    },
}

SUPPORTED_LANGUAGES = ("vi", "en")


def translate(key: str, language: str = "vi", **params: object) -> str:
    entry = STRINGS[key]
    text = entry.get(language, entry["vi"])
    return text.format(**params) if params else text
