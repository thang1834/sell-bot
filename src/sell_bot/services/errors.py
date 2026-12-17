"""Domain errors raised by services; handlers translate them for users."""

from __future__ import annotations


class DomainError(ValueError):
    code = "domain_error"


class NotFoundError(DomainError):
    code = "not_found"


class ShopClosedError(DomainError):
    code = "shop_closed"


class PlanLimitError(DomainError):
    code = "plan_limit"

    def __init__(self, limit_key: str, limit: int) -> None:
        super().__init__(f"plan limit reached: {limit_key}={limit}")
        self.limit_key = limit_key
        self.limit = limit


class PlanFeatureError(DomainError):
    code = "plan_feature"

    def __init__(self, feature: str) -> None:
        super().__init__(f"plan does not include feature: {feature}")
        self.feature = feature


class OutOfStockError(DomainError):
    code = "out_of_stock"


class InsufficientBalanceError(DomainError):
    code = "insufficient_balance"


class InvalidStateError(DomainError):
    code = "invalid_state"
