"""Paddle flat subscription configuration, signatures and durable event intake."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, ROUND_DOWN
from typing import Any, Protocol

from paddle_billing.Notifications.Secret import Secret
from paddle_billing.Notifications.Verifier import Verifier


@dataclass(frozen=True)
class PaddleConfig:
    api_key: str
    webhook_secret: str
    environment: str
    free_price_id: str
    starter_price_id: str
    pro_price_id: str
    business_price_id: str
    enterprise_price_id: str

    def price_map(self) -> dict[str, str]:
        """Configured prices for every supported catalog tier."""
        prices = {plan: price for plan, price in
                  (("free", self.free_price_id), ("starter", self.starter_price_id),
                   ("pro", self.pro_price_id), ("business", self.business_price_id),
                   ("enterprise", self.enterprise_price_id)) if price}
        if len(set(prices.values())) != len(prices):
            raise ValueError("Paddle plan prices must be distinct")
        return prices


def all_price_ids(config: PaddleConfig) -> set[str]:
    """Return every configured C6 catalog price, excluding empty IDs."""
    return set(config.price_map().values())


@dataclass(frozen=True)
class RawEvent:
    headers: dict[str, str]
    body: bytes


class EventRepository(Protocol):
    async def insert_billing_event(self, event_id: str, event: dict[str, Any]) -> bool: ...


def verify_signature(body: bytes, signature: str | None, secret: str) -> bool:
    if not signature or not secret:
        return False
    try:
        return bool(Verifier(maximum_variance=300).verify(
            RawEvent(headers={"Paddle-Signature": signature}, body=body), Secret(secret)))
    except (ValueError, TypeError, KeyError):
        return False


async def ingest(repository: EventRepository, event: dict[str, Any]) -> bool:
    event_id = event.get("event_id")
    if (not isinstance(event_id, str) or not event_id or not isinstance(event.get("event_type"), str)
            or not isinstance(event.get("data"), dict) or not isinstance(event.get("occurred_at"), str)):
        raise ValueError("Paddle event fields missing")
    try:
        datetime.fromisoformat(event["occurred_at"].replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("Paddle event timestamp invalid") from None
    return await repository.insert_billing_event(event_id, event)

def money(value: Any) -> Decimal:
    return Decimal(str(value))


def split_cents(total: Decimal) -> tuple[int, Decimal]:
    if total < 0:
        raise ValueError("Negative bill")
    cents = int((total / Decimal("0.01")).to_integral_value(rounding=ROUND_DOWN))
    return cents, total - Decimal(cents) * Decimal("0.01")
