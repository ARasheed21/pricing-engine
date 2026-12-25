"""A policy with simple facts: each test says what the rules and limits answer."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from pricing_engine import Band, Policy, Signal, Step

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
STEPS = (
    Step(Decimal(50), Decimal(1)),
    Step(Decimal(200), Decimal(5)),
    Step(None, Decimal(10)),
)
MESSAGES = {
    "no_rule": "No rule applies.",
    "cancelled_out": "The reasons cancel each other out.",
    "limit": "The limits leave no room.",
    "too_small": "The change is too small.",
    "closed": "Nothing can be sold now.",
    "demand": "{sold} of {total} are sold.",
    "others": "Others charge about {price}.",
}


@dataclass(frozen=True)
class Facts:
    price: Decimal
    demand: Decimal | None = None
    others: Decimal | None = None
    earlier: Decimal | None = None
    """The price of 30 days ago: at most 15% away from it."""
    lowest: Decimal | None = None
    closed: bool = False
    currency: str = "USD"


def _demand(facts: Facts, now: datetime) -> Signal | None:
    if facts.demand is None:
        return None
    return Signal("demand", facts.demand, {"sold": 15, "total": 20})


def _others(facts: Facts, now: datetime) -> Signal | None:
    if facts.others is None:
        return None
    return Signal("others", facts.others, {"price": "$150"})


def _closed(facts: Facts, now: datetime) -> str | None:
    return "closed" if facts.closed else None


def _max_change(facts: Facts, now: datetime) -> Band | None:
    if facts.earlier is None:
        return None
    return Band(
        "max_change",
        low=facts.earlier * Decimal("0.85"),
        high=facts.earlier * Decimal("1.15"),
    )


def _lowest(facts: Facts, now: datetime) -> Band | None:
    return None if facts.lowest is None else Band("lowest_price", low=facts.lowest)


def always(code: str, percent: int) -> Callable[[Facts, datetime], Signal]:
    return lambda facts, now: Signal(code, Decimal(percent), {})


POLICY: Policy[Facts] = Policy(
    version="test-1",
    blocks=(_closed,),
    groups=((_demand,), (_others,)),
    limits=(_max_change, _lowest),
    steps=STEPS,
    messages=MESSAGES,
)
