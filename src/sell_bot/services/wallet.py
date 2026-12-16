"""Per-shop wallet with append-only ledger (feature 17).

Every balance change is a ledger entry with a unique idempotency key; the
cached ``wallets.balance_vnd`` is only written here, in the same transaction.
"""

from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from sell_bot.db.models import LedgerEntry, Wallet
from sell_bot.services.errors import InsufficientBalanceError, InvalidStateError


class WalletService:
    def __init__(self, session: AsyncSession, shop_id: int) -> None:
        self._session = session
        self._shop_id = shop_id

    async def get_or_create_wallet(self, customer_id: int) -> Wallet:
        wallet = await self._session.scalar(
            select(Wallet).where(Wallet.shop_id == self._shop_id, Wallet.customer_id == customer_id)
        )
        if wallet is None:
            wallet = Wallet(shop_id=self._shop_id, customer_id=customer_id, balance_vnd=0)
            self._session.add(wallet)
            await self._session.flush()
        return wallet

    async def balance(self, customer_id: int) -> int:
        wallet = await self.get_or_create_wallet(customer_id)
        return wallet.balance_vnd

    async def _existing_entry(self, idempotency_key: str) -> LedgerEntry | None:
        return await self._session.scalar(
            select(LedgerEntry).where(
                LedgerEntry.shop_id == self._shop_id,
                LedgerEntry.idempotency_key == idempotency_key,
            )
        )

    async def apply(
        self,
        customer_id: int,
        amount_vnd: int,
        *,
        kind: str,
        idempotency_key: str,
        ref_type: str = "",
        ref_id: str = "",
        note: str = "",
    ) -> tuple[LedgerEntry, bool]:
        """Apply one ledger movement. Returns (entry, created)."""
        if amount_vnd == 0:
            raise InvalidStateError("ledger amount cannot be zero")
        existing = await self._existing_entry(idempotency_key)
        if existing is not None:
            return existing, False
        wallet = await self.get_or_create_wallet(customer_id)
        if amount_vnd < 0:
            # Conditional debit: never goes negative, safe under concurrency.
            result = await self._session.execute(
                update(Wallet)
                .where(
                    Wallet.id == wallet.id,
                    Wallet.shop_id == self._shop_id,
                    Wallet.balance_vnd >= -amount_vnd,
                )
                .values(balance_vnd=Wallet.balance_vnd + amount_vnd)
            )
            if not result.rowcount:
                raise InsufficientBalanceError("wallet balance is not enough")
        else:
            await self._session.execute(
                update(Wallet)
                .where(Wallet.id == wallet.id, Wallet.shop_id == self._shop_id)
                .values(balance_vnd=Wallet.balance_vnd + amount_vnd)
            )
        await self._session.refresh(wallet)
        entry = LedgerEntry(
            shop_id=self._shop_id,
            wallet_id=wallet.id,
            customer_id=customer_id,
            amount_vnd=amount_vnd,
            balance_after_vnd=wallet.balance_vnd,
            kind=kind,
            ref_type=ref_type,
            ref_id=ref_id,
            idempotency_key=idempotency_key,
            note=note,
        )
        self._session.add(entry)
        await self._session.flush()
        return entry, True

    async def credit(self, customer_id: int, amount_vnd: int, **kwargs) -> tuple[LedgerEntry, bool]:
        if amount_vnd <= 0:
            raise InvalidStateError("credit amount must be positive")
        return await self.apply(customer_id, amount_vnd, **kwargs)

    async def debit(self, customer_id: int, amount_vnd: int, **kwargs) -> tuple[LedgerEntry, bool]:
        if amount_vnd <= 0:
            raise InvalidStateError("debit amount must be positive")
        return await self.apply(customer_id, -amount_vnd, **kwargs)

    async def history(self, customer_id: int, limit: int = 20) -> list[LedgerEntry]:
        result = await self._session.execute(
            select(LedgerEntry)
            .where(
                LedgerEntry.shop_id == self._shop_id,
                LedgerEntry.customer_id == customer_id,
            )
            .order_by(LedgerEntry.id.desc())
            .limit(limit)
        )
        return list(result.scalars())

    async def verify_balance(self, customer_id: int) -> bool:
        """Cached balance must equal the sum of ledger entries."""
        from sqlalchemy import func

        wallet = await self.get_or_create_wallet(customer_id)
        total = await self._session.scalar(
            select(func.coalesce(func.sum(LedgerEntry.amount_vnd), 0)).where(
                LedgerEntry.shop_id == self._shop_id,
                LedgerEntry.wallet_id == wallet.id,
            )
        )
        return int(total or 0) == wallet.balance_vnd
