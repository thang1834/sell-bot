from sell_bot.bot.keyboards import language_keyboard, main_menu_keyboard
from sell_bot.bot.middleware import ShopContextMiddleware
from sell_bot.cache import RateLimiter, ShopCache
from sell_bot.i18n import translate


class FakeRedis:
    def __init__(self):
        self.store = {}
        self.counters = {}

    async def get(self, key):
        return self.store.get(key)

    async def set(self, key, value, ex=None):
        self.store[key] = value

    async def delete(self, key):
        self.store.pop(key, None)

    async def incr(self, key):
        self.counters[key] = self.counters.get(key, 0) + 1
        return self.counters[key]

    async def expire(self, key, seconds):
        return True


async def test_shop_cache_is_scoped():
    cache = ShopCache(FakeRedis())
    await cache.set_json(1, "catalog", {"items": [1]})
    assert await cache.get_json(1, "catalog") == {"items": [1]}
    assert await cache.get_json(2, "catalog") is None
    await cache.invalidate(1, "catalog")
    assert await cache.get_json(1, "catalog") is None


async def test_rate_limiter_blocks_after_limit():
    limiter = RateLimiter(FakeRedis(), limit_per_minute=3)
    results = [await limiter.allow(1, 555, "message") for _ in range(5)]
    assert results == [True, True, True, False, False]
    # A different shop has its own budget for the same user.
    assert await limiter.allow(2, 555, "message")


def test_keyboards_two_columns_and_callbacks():
    menu = main_menu_keyboard("vi")
    assert [len(row) for row in menu.inline_keyboard] == [2, 2, 1]
    callbacks = [b.callback_data for row in menu.inline_keyboard for b in row]
    assert callbacks == [
        "menu:buy",
        "menu:orders",
        "menu:topup",
        "menu:support",
        "menu:language",
    ]
    assert all(len(c.encode()) <= 64 for c in callbacks)
    lang = language_keyboard()
    assert [b.callback_data for b in lang.inline_keyboard[0]] == ["setlang:vi", "setlang:en"]


def test_i18n_both_languages():
    assert "Mua hàng" == translate("menu_buy", "vi")
    assert "Shop" == translate("menu_buy", "en")
    assert "160" not in translate("welcome", "vi", name="An", shop="Shop A")


class FakeBot:
    def __init__(self, bot_id):
        self.id = bot_id


async def test_shop_context_middleware_routes_and_drops_unknown():
    middleware = ShopContextMiddleware({100: None, 200: 7})
    seen = {}

    async def handler(event, data):
        seen.update(data)
        return "handled"

    assert await middleware(handler, object(), {"bot": FakeBot(200)}) == "handled"
    assert seen["shop_id"] == 7
    assert await middleware(handler, object(), {"bot": FakeBot(999)}) is None
