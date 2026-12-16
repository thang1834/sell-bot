"""Phase 1 bot wiring and reconciliation worker tests."""

import base64

from sell_bot.bot.handlers_phase1 import router
from sell_bot.bot.keyboards import pagination_row, two_column
from sell_bot.crypto import SecretCipher
from sell_bot.i18n import STRINGS
from sell_bot.payments.mock import MockBankTransfer, MockGasAdapter, MockGasEndpoint
from sell_bot.services.orders import OrderService
from sell_bot.services.worker import reconcile_all_shops
from tests.test_phase1_services import GAS_SECRET, make_customer, make_shop

CIPHER = SecretCipher(base64.b64decode(base64.b64encode(b"k" * 32)))


def test_phase1_router_and_keyboards():
    assert router.name == "phase1"
    markup = two_column([("A", "a"), ("B", "b"), ("C", "c")])
    assert [len(row) for row in markup.inline_keyboard] == [2, 1]
    assert pagination_row(2, 5, "orders", "vi")[1][0] == "2/5"
    for key, entry in STRINGS.items():
        assert entry.get("vi") and entry.get("en"), key


async def test_worker_reconciles_pending_topup(session_factory):
    async with session_factory() as session:
        shop, _owner = await make_shop(session, slug="worker-shop", owner_id=300)
        customer = await make_customer(session, shop.id, 301)
        orders = OrderService(session, shop.id, CIPHER)
        intent = await orders.create_topup_intent(customer.id, 60000)
        code, customer_id = intent.code, customer.id
        await session.commit()
    endpoint = MockGasEndpoint(
        shared_secret=GAS_SECRET,
        transfers=[MockBankTransfer("bank-w1", code, 60000)],
    )
    seen = []

    async def notify(shop_id, cust_id, result):
        seen.append((shop_id, cust_id, result.events[0].kind))

    stats = await reconcile_all_shops(
        session_factory, CIPHER, MockGasAdapter(endpoint), notify=notify
    )
    assert stats["matched"] == 1 and seen[0][1] == customer_id
    # Second sweep: nothing pending, no double credit.
    stats = await reconcile_all_shops(
        session_factory, CIPHER, MockGasAdapter(endpoint), notify=notify
    )
    assert stats["matched"] == 0
    async with session_factory() as session:
        from sell_bot.services.wallet import WalletService

        assert await WalletService(session, shop.id).balance(customer_id) == 60000
