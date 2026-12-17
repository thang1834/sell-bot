"""i18n parity and hard-coded string baseline.

STRINGS must stay complete in both languages with matching placeholders,
every translate() key must exist, and hard-coded Vietnamese user-facing
fragments outside i18n.py must not grow beyond the audited baseline
(2026-12-17 scenario audit). Lower the baseline as strings move into
STRINGS; never raise it without a deliberate decision.
"""

import ast
import re
import string
from pathlib import Path

from sell_bot.i18n import STRINGS

SRC = Path(__file__).resolve().parent.parent / "src" / "sell_bot"
VI = re.compile(
    r"[àáâãèéêìíòóôõùúýăđơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]",
    re.IGNORECASE,
)

# Audited 2026-12-17: Vietnamese string fragments still hard-coded outside
# i18n.py (admin/report/forecast screens, service notification events).
HARDCODED_VI_BASELINE = {
    "bot/handlers_phase1.py": 6,
    "bot/handlers_phase2.py": 13,
    "bot/handlers_phase3.py": 31,
    "services/manual_reconciliation.py": 3,
    "services/orders.py": 13,
    "services/warranty.py": 4,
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
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and VI.search(node.value)
    )


def test_no_new_hardcoded_vietnamese():
    for relative, baseline in HARDCODED_VI_BASELINE.items():
        count = _vi_fragments(SRC / relative)
        assert count <= baseline, f"{relative}: {count} > baseline {baseline}"
    # Customer-facing entry points stay fully translated (the language
    # picker label "Tiếng Việt" in keyboards.py is intentional).
    assert _vi_fragments(SRC / "bot/handlers.py") == 0
    assert _vi_fragments(SRC / "bot/keyboards.py") == 1
