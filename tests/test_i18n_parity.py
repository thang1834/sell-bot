"""i18n parity: complete vi/en, no hard-coded user-facing Vietnamese.

Every user-facing string lives in STRINGS (bot) or the Mini App dictionary.
The only allowed Vietnamese fragments outside i18n.py are the language
picker label "Tiếng Việt" (keyboards.py) and the currency suffix "đ"
(services/common.py format_money) — both intentional, documented here.
"""

import ast
import re
import string
from pathlib import Path

from sell_bot.i18n import STRINGS, translate
from sell_bot.services.notifications import ShopEvent

SRC = Path(__file__).resolve().parent.parent / "src" / "sell_bot"
VI = re.compile(
    r"[àáâãèéêìíòóôõùúýăđơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]",
    re.IGNORECASE,
)

ALLOWED_VI_FRAGMENTS = {
    "bot/keyboards.py": 1,  # "Tiếng Việt" language-picker label
    "services/common.py": 1,  # "đ" currency suffix in format_money
    # Google Sheets tab names requested in Vietnamese (data labels, not UI).
    "services/google_sync.py": 8,
}


def _placeholders(text: str) -> set[str]:
    return {field for _lit, field, _spec, _conv in string.Formatter().parse(text) if field}


def test_strings_complete_both_languages():
    assert STRINGS
    for key, entry in STRINGS.items():
        assert set(entry) == {"vi", "en"}, key
        assert entry["vi"].strip() and entry["en"].strip(), key
        assert _placeholders(entry["vi"]) == _placeholders(entry["en"]), key


def test_every_translate_key_exists():
    used = set()
    for path in SRC.rglob("*.py"):
        if path.name == "i18n.py":
            continue
        used.update(re.findall(r'translate\(\s*"([a-z0-9_]+)"', path.read_text()))
    assert used <= set(STRINGS), sorted(used - set(STRINGS))


def _vi_fragments(path: Path) -> int:
    tree = ast.parse(path.read_text())
    return sum(
        1
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and VI.search(node.value)
    )


def test_no_hardcoded_vietnamese_outside_i18n():
    for path in SRC.rglob("*.py"):
        if path.name == "i18n.py":
            continue
        relative = str(path.relative_to(SRC))
        allowed = ALLOWED_VI_FRAGMENTS.get(relative, 0)
        count = _vi_fragments(path)
        assert count <= allowed, f"{relative}: {count} hard-coded VI fragments > {allowed}"


def test_no_hardcoded_usage_strings():
    for path in (SRC / "bot").glob("handlers*.py"):
        text = path.read_text()
        # Command syntax goes through usage_generic/usage_* keys; docstrings
        # describing usage are developer documentation, not user strings.
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith('"""') or stripped.startswith("#"):
                continue
            assert '"Usage:' not in line and "'Usage:" not in line, f"{path}: {line}"


def test_notification_events_render_both_languages():
    event = ShopEvent(
        kind="new_order_wallet",
        shop_id=1,
        order_id=7,
        params={"order": 7, "product": "Canva", "qty": 2, "total": "60.000đ"},
    )
    assert event.render("vi").startswith("Đơn mới #7")
    assert event.render("en").startswith("New order #7")
    low = ShopEvent(kind="low_stock", shop_id=1, params={"variant": 3, "available": 1})
    assert "Sắp hết kho" in low.render("vi")
    assert "Low stock" in low.render("en")
    assert translate("usage_generic", "en", usage="/admin_x").startswith("Usage:")
    assert translate("usage_generic", "vi", usage="/admin_x").startswith("Cú pháp:")


def test_miniapp_dictionary_parity():
    js = (SRC / "web" / "static" / "app.js").read_text()
    assert "language_code" in js
    vi_block = js.split("vi: {", 1)[1].split("},", 1)[0]
    en_block = js.split("en: {", 1)[1].split("},", 1)[0]
    key_pattern = re.compile(r"^\s*(\w+):", re.MULTILINE)
    assert set(key_pattern.findall(vi_block)) == set(key_pattern.findall(en_block))


# Telegram ParseMode.HTML only accepts a small tag set; a usage placeholder
# like <id> makes the whole message fail with "Unsupported start tag".
TELEGRAM_HTML_TAGS = {
    "b", "strong", "i", "em", "u", "ins", "s", "strike", "del",
    "code", "pre", "a", "tg-spoiler", "blockquote",
}
TAG = re.compile(r"</?([a-zA-Z][a-zA-Z0-9-]*)[^<>]*>")


def test_i18n_strings_have_no_invalid_telegram_html_tags():
    for key, entry in STRINGS.items():
        for language, text in entry.items():
            for tag in TAG.findall(text):
                assert tag.lower() in TELEGRAM_HTML_TAGS, (key, language, tag)
            for tag in TELEGRAM_HTML_TAGS:
                assert text.count(f"<{tag}>") == text.count(f"</{tag}>"), (key, language, tag)
            # Any remaining raw <...> is an unescaped placeholder.
            assert not re.search(r"<(?![a-zA-Z/])", text), (key, language)
            assert "&lt;" in text or "<" not in re.sub(
                r"</?(?:b|strong|i|em|u|ins|s|strike|del|code|pre|a|tg-spoiler|blockquote)\b[^<>]*>",
                "",
                text,
            ), (key, language, text)


def test_handler_usage_strings_escape_placeholders():
    for path in (SRC / "bot").glob("handlers*.py"):
        for line in path.read_text().splitlines():
            if "usage=" in line or 'DomainError("usage:' in line:
                for tag in TAG.findall(line):
                    assert tag.lower() in TELEGRAM_HTML_TAGS, (path.name, line)
