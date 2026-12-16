"""Catalog, variants, encrypted stock and storefront browsing (features 11-14)."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from sell_bot.crypto import SecretCipher, content_hash
from sell_bot.db.models import Category, Product, StockItem, Variant
from sell_bot.security.roles import Actor, Role, record_admin_action
from sell_bot.services.common import aware, enforce_limit, get_shop, utcnow
from sell_bot.services.errors import InvalidStateError, NotFoundError

PAGE_SIZE = 8


@dataclass
class ImportResult:
    added: int
    duplicates: int
    blank: int


@dataclass
class ProductCard:
    product: Product
    variants: list[Variant]
    stock_by_variant: dict[int, int | None]  # None = manual delivery, no stock pool

    @property
    def min_price_vnd(self) -> int | None:
        prices = [v.price_vnd for v in self.variants]
        return min(prices) if prices else None

    @property
    def in_stock(self) -> bool:
        return any(stock is None or stock > 0 for stock in self.stock_by_variant.values())


@dataclass
class Page:
    items: list[ProductCard]
    page: int
    total_pages: int
    total: int


class CatalogService:
    def __init__(self, session: AsyncSession, shop_id: int, cipher: SecretCipher) -> None:
        self._session = session
        self._shop_id = shop_id
        self._cipher = cipher

    def _require_manager(self, actor: Actor) -> None:
        if actor.shop_id != self._shop_id and actor.role is not Role.PLATFORM_ADMIN:
            raise InvalidStateError("actor belongs to another shop")
        actor.require(Role.SHOP_STAFF)

    # -- Categories / products / variants ----------------------------------

    async def create_category(self, actor: Actor, name: str, sort_order: int = 0) -> Category:
        self._require_manager(actor)
        shop = await get_shop(self._session, self._shop_id)
        await enforce_limit(self._session, shop, "max_categories", Category)
        category = Category(shop_id=self._shop_id, name=name.strip(), sort_order=sort_order)
        self._session.add(category)
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "category_created",
            target_type="category",
            target_id=str(category.id),
        )
        return category

    async def list_categories(self, *, visible_only: bool = True) -> list[Category]:
        stmt = select(Category).where(Category.shop_id == self._shop_id)
        if visible_only:
            stmt = stmt.where(Category.is_visible.is_(True))
        result = await self._session.execute(stmt.order_by(Category.sort_order, Category.id))
        return list(result.scalars())

    async def get_category(self, category_id: int) -> Category:
        category = await self._session.scalar(
            select(Category).where(Category.shop_id == self._shop_id, Category.id == category_id)
        )
        if category is None:
            raise NotFoundError("category not found")
        return category

    async def create_product(
        self,
        actor: Actor,
        category_id: int,
        name: str,
        description: str = "",
        sort_order: int = 0,
    ) -> Product:
        self._require_manager(actor)
        await self.get_category(category_id)
        shop = await get_shop(self._session, self._shop_id)
        await enforce_limit(self._session, shop, "max_products", Product)
        product = Product(
            shop_id=self._shop_id,
            category_id=category_id,
            name=name.strip(),
            description=description.strip(),
            sort_order=sort_order,
        )
        self._session.add(product)
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "product_created",
            target_type="product",
            target_id=str(product.id),
        )
        return product

    async def get_product(self, product_id: int) -> Product:
        product = await self._session.scalar(
            select(Product).where(Product.shop_id == self._shop_id, Product.id == product_id)
        )
        if product is None:
            raise NotFoundError("product not found")
        return product

    async def create_variant(
        self,
        actor: Actor,
        product_id: int,
        *,
        price_vnd: int,
        label: str = "",
        duration_label: str = "",
        duration_days: int | None = None,
        warranty_kind: str = "none",
        warranty_days: int | None = None,
        delivery_kind: str = "account",
        max_qty_per_order: int = 10,
        sort_order: int = 0,
    ) -> Variant:
        self._require_manager(actor)
        await self.get_product(product_id)
        shop = await get_shop(self._session, self._shop_id)
        await enforce_limit(self._session, shop, "max_variants", Variant)
        variant = Variant(
            shop_id=self._shop_id,
            product_id=product_id,
            price_vnd=price_vnd,
            label=label.strip(),
            duration_label=duration_label.strip(),
            duration_days=duration_days,
            warranty_kind=warranty_kind,
            warranty_days=warranty_days,
            delivery_kind=delivery_kind,
            max_qty_per_order=max_qty_per_order,
            sort_order=sort_order,
        )
        self._session.add(variant)
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "variant_created",
            target_type="variant",
            target_id=str(variant.id),
        )
        return variant

    async def get_variant(self, variant_id: int) -> Variant:
        variant = await self._session.scalar(
            select(Variant).where(Variant.shop_id == self._shop_id, Variant.id == variant_id)
        )
        if variant is None:
            raise NotFoundError("variant not found")
        return variant

    async def list_variants(self, product_id: int, *, visible_only: bool = True) -> list[Variant]:
        stmt = select(Variant).where(
            Variant.shop_id == self._shop_id, Variant.product_id == product_id
        )
        if visible_only:
            stmt = stmt.where(Variant.is_visible.is_(True))
        result = await self._session.execute(stmt.order_by(Variant.sort_order, Variant.id))
        return list(result.scalars())

    # -- Stock --------------------------------------------------------------

    async def release_expired_reservations(self) -> int:
        """Lazy expiry: return overdue reserved items to the available pool."""
        from sell_bot.db.models import Reservation

        now = utcnow()
        result = await self._session.execute(
            update(StockItem)
            .where(
                StockItem.shop_id == self._shop_id,
                StockItem.status == "reserved",
                StockItem.reserved_until.is_not(None),
                StockItem.reserved_until < now,
            )
            .values(status="available", reserved_order_id=None, reserved_until=None)
        )
        await self._session.execute(
            update(Reservation)
            .where(
                Reservation.shop_id == self._shop_id,
                Reservation.status == "active",
                Reservation.expires_at < now,
            )
            .values(status="expired")
        )
        await self._session.flush()
        return int(result.rowcount or 0)

    async def available_stock(self, variant_id: int) -> int:
        await self.release_expired_reservations()
        count = await self._session.scalar(
            select(func.count())
            .select_from(StockItem)
            .where(
                StockItem.shop_id == self._shop_id,
                StockItem.variant_id == variant_id,
                StockItem.status == "available",
            )
        )
        return int(count or 0)

    async def import_stock(self, actor: Actor, variant_id: int, lines: list[str]) -> ImportResult:
        self._require_manager(actor)
        variant = await self.get_variant(variant_id)
        if variant.delivery_kind == "manual":
            raise InvalidStateError("manual-delivery variants have no stock pool")
        shop = await get_shop(self._session, self._shop_id)
        cleaned = [line.strip() for line in lines]
        blank = sum(1 for line in cleaned if not line)
        candidates = [line for line in cleaned if line]
        await enforce_limit(
            self._session, shop, "max_stock_items", StockItem, extra=len(candidates)
        )
        existing = set(
            (
                await self._session.execute(
                    select(StockItem.content_hash).where(
                        StockItem.shop_id == self._shop_id,
                        StockItem.variant_id == variant_id,
                    )
                )
            ).scalars()
        )
        added = duplicates = 0
        seen: set[str] = set()
        for line in candidates:
            digest = content_hash(line)
            if digest in existing or digest in seen:
                duplicates += 1
                continue
            seen.add(digest)
            self._session.add(
                StockItem(
                    shop_id=self._shop_id,
                    variant_id=variant_id,
                    content_encrypted=self._cipher.encrypt(line),
                    content_hash=digest,
                    status="available",
                )
            )
            added += 1
        await self._session.flush()
        await record_admin_action(
            self._session,
            actor,
            "stock_imported",
            target_type="variant",
            target_id=str(variant_id),
            detail={"added": added, "duplicates": duplicates},
        )
        return ImportResult(added=added, duplicates=duplicates, blank=blank)

    async def stock_counts(self) -> dict[int, int]:
        await self.release_expired_reservations()
        rows = await self._session.execute(
            select(StockItem.variant_id, func.count())
            .where(StockItem.shop_id == self._shop_id, StockItem.status == "available")
            .group_by(StockItem.variant_id)
        )
        return {int(variant_id): int(count) for variant_id, count in rows}

    # -- Phase 2 shop administration (features 25-26) ------------------------

    def _require_owner(self, actor: Actor) -> None:
        if actor.shop_id != self._shop_id and actor.role is not Role.PLATFORM_ADMIN:
            raise InvalidStateError("actor belongs to another shop")
        actor.require(Role.SHOP_OWNER)

    async def _audit(self, actor, action, target_type, target_id, detail=None):
        await record_admin_action(
            self._session,
            actor,
            action,
            target_type=target_type,
            target_id=str(target_id),
            detail=detail or {},
        )

    async def update_category(
        self, actor: Actor, category_id: int, *, name=None, sort_order=None, is_visible=None
    ) -> Category:
        self._require_owner(actor)
        category = await self.get_category(category_id)
        if name is not None:
            if not name.strip():
                raise InvalidStateError("category name is required")
            category.name = name.strip()
        if sort_order is not None:
            category.sort_order = sort_order
        if is_visible is not None:
            category.is_visible = is_visible
        await self._session.flush()
        await self._audit(actor, "category_updated", "category", category.id)
        return category

    async def list_products_admin(self, category_id: int | None = None) -> list[Product]:
        stmt = select(Product).where(Product.shop_id == self._shop_id)
        if category_id is not None:
            stmt = stmt.where(Product.category_id == category_id)
        result = await self._session.execute(stmt.order_by(Product.sort_order, Product.id))
        return list(result.scalars())

    async def update_product(
        self,
        actor: Actor,
        product_id: int,
        *,
        name=None,
        description=None,
        category_id=None,
        sort_order=None,
        is_visible=None,
    ) -> Product:
        self._require_owner(actor)
        product = await self.get_product(product_id)
        if category_id is not None:
            await self.get_category(category_id)
            product.category_id = category_id
        if name is not None:
            if not name.strip():
                raise InvalidStateError("product name is required")
            product.name = name.strip()
        if description is not None:
            product.description = description.strip()
        if sort_order is not None:
            product.sort_order = sort_order
        if is_visible is not None:
            product.is_visible = is_visible
        await self._session.flush()
        await self._audit(actor, "product_updated", "product", product.id)
        return product

    async def update_variant(
        self,
        actor: Actor,
        variant_id: int,
        *,
        price_vnd=None,
        label=None,
        sort_order=None,
        is_visible=None,
        max_qty_per_order=None,
        max_qty_per_customer=None,
    ) -> Variant:
        self._require_owner(actor)
        variant = await self.get_variant(variant_id)
        detail = {}
        if price_vnd is not None:
            if price_vnd < 0:
                raise InvalidStateError("price cannot be negative")
            detail = {"old_price_vnd": variant.price_vnd, "new_price_vnd": price_vnd}
            variant.price_vnd = price_vnd
        if label is not None:
            variant.label = label.strip()
        if sort_order is not None:
            variant.sort_order = sort_order
        if is_visible is not None:
            variant.is_visible = is_visible
        if max_qty_per_order is not None:
            if max_qty_per_order <= 0:
                raise InvalidStateError("max quantity per order must be positive")
            variant.max_qty_per_order = max_qty_per_order
        if max_qty_per_customer is not None:
            if max_qty_per_customer <= 0:
                raise InvalidStateError("max quantity per customer must be positive")
            variant.max_qty_per_customer = max_qty_per_customer
        await self._session.flush()
        await self._audit(actor, "variant_updated", "variant", variant.id, detail)
        return variant

    async def stock_detail(self) -> list[dict]:
        """Per-variant stock counts by status plus low-stock flag (feature 26)."""
        await self.release_expired_reservations()
        shop = await get_shop(self._session, self._shop_id)
        variants = list(
            (
                await self._session.execute(
                    select(Variant)
                    .where(Variant.shop_id == self._shop_id)
                    .order_by(Variant.product_id, Variant.sort_order, Variant.id)
                )
            ).scalars()
        )
        rows = await self._session.execute(
            select(StockItem.variant_id, StockItem.status, func.count())
            .where(StockItem.shop_id == self._shop_id)
            .group_by(StockItem.variant_id, StockItem.status)
        )
        counts: dict[int, dict[str, int]] = {}
        for variant_id, status, count in rows:
            counts.setdefault(int(variant_id), {})[status] = int(count)
        detail = []
        for variant in variants:
            by_status = counts.get(variant.id, {})
            available = by_status.get("available", 0)
            detail.append(
                {
                    "variant_id": variant.id,
                    "product_id": variant.product_id,
                    "label": variant.label,
                    "delivery_kind": variant.delivery_kind,
                    "available": available,
                    "reserved": by_status.get("reserved", 0),
                    "sold": by_status.get("sold", 0),
                    "void": by_status.get("void", 0),
                    "low_stock": variant.delivery_kind != "manual"
                    and available <= shop.low_stock_threshold,
                }
            )
        return detail

    async def void_stock_item(
        self, actor: Actor, stock_item_id: int, *, reason: str = ""
    ) -> StockItem:
        """Void an unsold faulty item; sold/reserved items are untouchable."""
        self._require_owner(actor)
        item = await self._session.scalar(
            select(StockItem).where(
                StockItem.shop_id == self._shop_id, StockItem.id == stock_item_id
            )
        )
        if item is None:
            raise NotFoundError("stock item not found")
        result = await self._session.execute(
            update(StockItem)
            .where(
                StockItem.id == item.id,
                StockItem.shop_id == self._shop_id,
                StockItem.status == "available",
            )
            .values(status="void", void_reason=reason.strip()[:300], voided_at=utcnow())
        )
        if not result.rowcount:
            raise InvalidStateError("only available stock can be voided")
        await self._session.refresh(item)
        await self._audit(
            actor, "stock_voided", "stock_item", item.id, {"reason": reason.strip()[:300]}
        )
        return item

    async def list_stock_items(
        self, variant_id: int, *, status: str = "available", limit: int = 20
    ) -> list[StockItem]:
        result = await self._session.execute(
            select(StockItem)
            .where(
                StockItem.shop_id == self._shop_id,
                StockItem.variant_id == variant_id,
                StockItem.status == status,
            )
            .order_by(StockItem.id)
            .limit(limit)
        )
        return list(result.scalars())

    # -- Storefront browsing -------------------------------------------------

    async def product_card(self, product_id: int) -> ProductCard:
        product = await self.get_product(product_id)
        variants = await self.list_variants(product_id)
        counts = await self.stock_counts()
        stock = {
            v.id: (None if v.delivery_kind == "manual" else counts.get(v.id, 0)) for v in variants
        }
        return ProductCard(product=product, variants=variants, stock_by_variant=stock)

    async def browse_products(
        self,
        *,
        category_id: int | None = None,
        query: str = "",
        in_stock_only: bool = False,
        page: int = 1,
        page_size: int = PAGE_SIZE,
    ) -> Page:
        await self.release_expired_reservations()
        stmt = select(Product).where(Product.shop_id == self._shop_id, Product.is_visible.is_(True))
        if category_id is not None:
            stmt = stmt.where(Product.category_id == category_id)
        if query.strip():
            pattern = f"%{query.strip()}%"
            stmt = stmt.where(or_(Product.name.ilike(pattern), Product.description.ilike(pattern)))
        products = list(
            (await self._session.execute(stmt.order_by(Product.sort_order, Product.id))).scalars()
        )
        cards = [await self.product_card(product.id) for product in products]
        cards = [card for card in cards if card.variants]
        if in_stock_only:
            cards = [card for card in cards if card.in_stock]
        total = len(cards)
        total_pages = max(1, (total + page_size - 1) // page_size)
        page = min(max(page, 1), total_pages)
        start = (page - 1) * page_size
        return Page(
            items=cards[start : start + page_size],
            page=page,
            total_pages=total_pages,
            total=total,
        )


def warranty_label(variant: Variant) -> str:
    return {
        "none": "KBH",
        "h24": "BH24H",
        "full": "BHF",
        "custom": f"BH{variant.warranty_days}D" if variant.warranty_days else "BH",
    }.get(variant.warranty_kind, variant.warranty_kind)


def warranty_expiry(variant: Variant, delivered_at=None):
    from datetime import timedelta

    start = delivered_at or utcnow()
    if variant.warranty_kind == "none":
        return None
    if variant.warranty_kind == "h24":
        return start + timedelta(hours=24)
    if variant.warranty_kind == "full":
        return start + timedelta(days=variant.duration_days) if variant.duration_days else None
    return start + timedelta(days=variant.warranty_days) if variant.warranty_days else None


__all__ = [
    "PAGE_SIZE",
    "CatalogService",
    "ImportResult",
    "Page",
    "ProductCard",
    "aware",
    "warranty_expiry",
    "warranty_label",
]
