"""The payment-gateway seam (FEE-UPI-1, 2026-12-02). External providers sit behind an interface (AGENTS.md
section 5.8); product code never imports a payment SDK.

Nothing implements `PaymentGateway` yet: the owner has not chosen a gateway (project decision log: no online payments
until one is picked). `NullGateway` is the default and says so. When a gateway is chosen, an adapter implements
`create_order` and `verify_event`, a webhook route passes events to `verify_event`, and a verified event confirms an
intent exactly as an office's confirmation does today (operations/upi.py). Money would then move through the
gateway, not through AcademicOS, and the adapter needs its own compliance review (docs/compliance.md).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Optional, Protocol


class GatewayNotConfigured(RuntimeError):
    """No payment gateway has been chosen or configured."""


@dataclass(frozen=True)
class GatewayOrder:
    order_id: str
    pay_url: str
    expires_at: Optional[str] = None


@dataclass(frozen=True)
class GatewayEvent:
    order_id: str
    paid: bool
    amount_paise: int
    bank_reference: str = ""


class PaymentGateway(Protocol):
    name: str

    def create_order(self, *, amount_paise: int, reference: str, description: str) -> GatewayOrder: ...

    def verify_event(self, headers: Mapping[str, str], body: bytes) -> Optional[GatewayEvent]:
        """The event if its signature checks out, else None. Never trust an unsigned body."""
        ...


class NullGateway:
    name = ""

    def create_order(self, *, amount_paise: int, reference: str, description: str) -> GatewayOrder:
        raise GatewayNotConfigured("no payment gateway is configured for this school")

    def verify_event(self, headers: Mapping[str, str], body: bytes) -> Optional[GatewayEvent]:
        return None


def gateway() -> PaymentGateway:
    return NullGateway()
