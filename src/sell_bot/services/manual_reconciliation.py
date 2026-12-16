"""Manual reconciliation queue for wrong-code/under/over transfers (34).

Every resolution is recorded with audit; crediting a wallet or assigning a
transfer to an order goes through the same bank-transaction dedupe anchor
as automatic reconciliation, so a case can never be processed twice.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from sell_bot.crypto import SecretCipher
from sell_bot.db.models import Customer, ManualReconciliationCase, PaymentIntent
from sell_bot.security.roles import Actor, Role, record_admin_action
from sell_bot.services.common import utcnow
from sell_bot.services.errors import InvalidStateError, NotFoundError
from sell_bot.services.orders import CheckoutResult, OrderService
from sell_bot.services.wallet import WalletService


@dataclass
class ManualResult:
    case: ManualReconciliationCase
    checkout: CheckoutResult | None = None
    customer_telegram_id: int | None = None
    customer_language: str = "vi"
    contents: list[str] = field(default_factory=list)


class ManualReconciliationService:
    def __init__(self, session: AsyncSession, shop_id: int, cipher: SecretCipher) -> None:
        self._session = session
        self._shop_id = shop_id
        self._cipher = cipher
        self._wallet = WalletService(session, shop_id)
        self._orders = OrderService(session, shop_id, cipher)

    def _require_staff(self, actor: Actor) -> None:
        if actor.shop_id != self._shop_id and actor.role is not Role.PLATFORM_ADMIN:
            raise InvalidStateError("actor belongs to another shop")
        actor.require(Role.SHOP_STAFF)

    async def open_case(
        self,
        actor: Actor,
        *,
        bank_tx_id: str,
        amount_vnd: int,
        description: str = "",
        payment_code: str = "",
        customer_id: int | None = None,
    ) -> ManualReconciliationCase:
        """Record an unmatched transfer seen on the bank statement."""
        self._require_staff(actor)
        if not bank_tx_id.strip() or amount_vnd == 0:
            raise InvalidStateError("bank transaction id and amount are required")
        intent = None
        if payment_code.strip():
            intent = await self._session.scalar(
                select(PaymentIntent).where(
                    PaymentIntent.shop_id == self._shop_id,
                    PaymentIntent.code == payment_code.strip().upper(),
                )
            )
            if intent is not None:
                customer_id = customer_id or intent.customer_id
        case = ManualReconciliationCase(
            shop_id=self._shop_id,
            bank_tx_id=bank_tx_id.strip(),
            amount_vnd=amount_vnd,
            description=description[:2000],
            payment_code=payment_code.strip().upper(),
            customer_id=customer_id,
            payment_intent_id=intent.id if intent else None,
            status="open",
        )
        self._session.add(case)
        try:
            await self._session.flush()
        except IntegrityError as exc:
            await self._session.rollback()
            raise InvalidStateError("this bank transaction already has a case") from exc
        await record_admin_action(
            self._session,
            actor,
            "manual_recon_opened",
            target_type="manual_reconciliation_case",
            target_id=str(case.id),
            detail={"amount_vnd": amount_vnd},
        )
        return case

    async def open_cases(self, limit: int = 50) -> list[ManualReconciliationCase]:
        result = await self._session.execute(
            select(ManualReconciliationCase)
            .where(
                ManualReconciliationCase.shop_id == self._shop_id,
                ManualReconciliationCase.status == "open",
            )
            .order_by(ManualReconciliationCase.id)
            .limit(limit)
        )
        return list(result.scalars())

    async def _open_case(self, case_id: int) -> ManualReconciliationCase:
        case = await self._session.scalar(
            select(ManualReconciliationCase).where(
                ManualReconciliationCase.shop_id == self._shop_id,
                ManualReconciliationCase.id == case_id,
            )
        )
        if case is None:
            raise NotFoundError("manual reconciliation case not found")
        if case.status != "open":
            raise InvalidStateError("case is already resolved")
        return case

    async def _finish(self, actor, case, status, resolution):
        case.status = status
        case.resolution = resolution.strip()[:300]
        case.resolved_at = utcnow()
        case.resolved_by_telegram_id = actor.telegram_user_id
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            f"manual_recon_{status}",
            target_type="manual_reconciliation_case",
            target_id=str(case.id),
            detail={"amount_vnd": case.amount_vnd, "resolution": case.resolution},
        )
        customer = None
        if case.customer_id:
            customer = await self._session.scalar(
                select(Customer).where(
                    Customer.shop_id == self._shop_id, Customer.id == case.customer_id
                )
            )
        return ManualResult(
            case=case,
            customer_telegram_id=customer.telegram_user_id if customer else None,
            customer_language=customer.language if customer else "vi",
        )

    async def credit_wallet(
        self, actor: Actor, case_id: int, *, customer_id: int | None = None, note: str = ""
    ) -> ManualResult:
        self._require_staff(actor)
        case = await self._open_case(case_id)
        target = customer_id or case.customer_id
        if target is None:
            raise InvalidStateError("customer is required to credit a wallet")
        if case.amount_vnd <= 0:
            raise InvalidStateError("only incoming transfers can credit a wallet")
        case.customer_id = target
        _entry, created = await self._wallet.credit(
            target,
            case.amount_vnd,
            kind="manual_recon_credit",
            idempotency_key=f"bank_tx:{case.bank_tx_id}",
            ref_type="manual_reconciliation_case",
            ref_id=str(case.id),
            note=note.strip()[:300],
        )
        if not created:
            raise InvalidStateError("this bank transaction was already credited")
        return await self._finish(actor, case, "credited", note or "Đã cộng vào ví khách.")

    async def assign_to_intent(
        self, actor: Actor, case_id: int, *, intent_id: int | None = None, note: str = ""
    ) -> ManualResult:
        self._require_staff(actor)
        case = await self._open_case(case_id)
        target_intent_id = intent_id or case.payment_intent_id
        if target_intent_id is None:
            raise InvalidStateError("payment intent is required")
        intent = await self._session.scalar(
            select(PaymentIntent).where(
                PaymentIntent.shop_id == self._shop_id, PaymentIntent.id == target_intent_id
            )
        )
        if intent is None:
            raise NotFoundError("payment intent not found")
        case.payment_intent_id = intent.id
        case.customer_id = intent.customer_id
        checkout = await self._orders.apply_manual_payment(
            intent,
            bank_tx_id=case.bank_tx_id,
            amount_vnd=case.amount_vnd,
            description=case.description,
        )
        if checkout.already_processed:
            raise InvalidStateError("this bank transaction was already processed")
        result = await self._finish(
            actor, case, "assigned", note or f"Đã gán cho mã {intent.code}."
        )
        result.checkout = checkout
        result.contents = checkout.contents
        return result

    async def mark_refunded(self, actor: Actor, case_id: int, *, note: str = "") -> ManualResult:
        """Record an out-of-band refund to the sender (no wallet movement)."""
        self._require_staff(actor)
        case = await self._open_case(case_id)
        return await self._finish(
            actor, case, "refunded", note or "Đã hoàn lại người chuyển ngoài bot."
        )

    async def reject(self, actor: Actor, case_id: int, *, reason: str) -> ManualResult:
        self._require_staff(actor)
        if not reason.strip():
            raise InvalidStateError("rejection reason is required")
        case = await self._open_case(case_id)
        return await self._finish(actor, case, "rejected", reason)
