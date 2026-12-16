import secrets
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from app.core.config import settings
from app.core.errors import APIError


@dataclass(frozen=True)
class ChargeResult:
    reference: str
    succeeded: bool = True


class PaymentProvider(Protocol):
    name: str

    def charge(
        self,
        *,
        amount: Decimal,
        currency: str,
        booking_reference: str,
        idempotency_key: str,
    ) -> ChargeResult: ...

    def refund(
        self,
        *,
        provider_reference: str,
        amount: Decimal,
        currency: str,
    ) -> bool: ...


class MockPaymentProvider:
    """Deterministic local provider that always succeeds.

    Replace or extend this class with an MTN MoMo implementation; the payment
    service only depends on the PaymentProvider protocol.
    """

    name = "mock"

    def charge(
        self,
        *,
        amount: Decimal,
        currency: str,
        booking_reference: str,
        idempotency_key: str,
    ) -> ChargeResult:
        token = secrets.token_hex(8)
        return ChargeResult(reference=f"mock_{booking_reference}_{token}")

    def refund(
        self,
        *,
        provider_reference: str,
        amount: Decimal,
        currency: str,
    ) -> bool:
        return True


_PROVIDERS: dict[str, PaymentProvider] = {
    MockPaymentProvider.name: MockPaymentProvider(),
}


def get_payment_provider(name: str | None = None) -> PaymentProvider:
    provider_name = name or settings.payment_provider
    provider = _PROVIDERS.get(provider_name)
    if provider is None:
        raise APIError(
            503,
            f"Payment provider '{provider_name}' is not configured",
            code="payment_provider_unavailable",
        )
    return provider
