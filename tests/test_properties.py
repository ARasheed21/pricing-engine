"""What holds for every price, whatever the rules and limits answer."""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from example import MESSAGES, NOW, POLICY
from pricing_engine import Band, Limit, NoSuggestion, Policy, Rule, Signal, Suggestion, recommend

prices = st.decimals("0.01", "99999999.99", places=2)
near_one = st.decimals("0.5", "1.5", places=3)
percents = st.integers(-120, 120).map(Decimal)


@dataclass(frozen=True)
class Anything:
    price: Decimal
    signals: tuple[Decimal | None, ...]
    bands: tuple[Band, ...]
    currency: str = "USD"


@st.composite
def anything(draw: st.DrawFn) -> Anything:
    """Limits lie near the price, because limits far away do nothing."""
    price = draw(prices)
    edges = st.none() | near_one.map(lambda factor: price * factor)
    bands = draw(st.lists(st.tuples(edges, edges), max_size=3))
    signals = draw(st.lists(st.none() | percents, min_size=1, max_size=3))
    return Anything(price, tuple(signals), tuple(Band("band", low, high) for low, high in bands))


def rule(index: int) -> Rule[Anything]:
    def answer(facts: Anything, now: datetime) -> Signal | None:
        percent = facts.signals[index]
        return None if percent is None else Signal("reason", percent, {})

    return answer


def limit(index: int) -> Limit[Anything]:
    return lambda facts, now: facts.bands[index]


def policy_for(facts: Anything) -> Policy[Anything]:
    return Policy(
        version="any",
        blocks=(),
        groups=tuple((rule(index),) for index in range(len(facts.signals))),
        limits=tuple(limit(index) for index in range(len(facts.bands))),
        steps=POLICY.steps,
        messages={**MESSAGES, "reason": "A reason."},
    )


@settings(max_examples=2000, deadline=None)
@given(anything())
def test_every_suggestion_keeps_its_promises(facts: Anything) -> None:
    policy = policy_for(facts)
    result = recommend(facts, policy, NOW)
    assert recommend(facts, policy, NOW) == result
    if isinstance(result, NoSuggestion):
        return

    for band in facts.bands:
        assert band.low is None or result.price >= band.low
        assert band.high is None or result.price <= band.high

    total = sum(percent for percent in facts.signals if percent is not None)
    assert (result.price > facts.price) if total > 0 else (result.price < facts.price)
    assert abs(result.price - facts.price) * 100 >= 3 * facts.price

    # Never further than the rules asked for, except for the rounding.
    target = facts.price * (100 + total) / 100
    size = 1 if target < 50 else 5 if target < 200 else 10
    assert (result.price - target if total > 0 else target - result.price) < size

    assert result.price > 0
    exponent = result.price.as_tuple().exponent
    assert isinstance(exponent, int)
    assert -2 <= exponent <= 0


@settings(max_examples=500, deadline=None)
@given(prices, percents)
def test_without_limits_the_price_is_the_nearest_step(price: Decimal, percent: Decimal) -> None:
    """So that the test above can't pass by never suggesting anything."""
    facts = Anything(price, (percent,), ())
    result = recommend(facts, policy_for(facts), NOW)
    target = price * (100 + percent) / 100
    if isinstance(result, Suggestion):
        assert abs(result.price - target) <= 5
    elif target > 0 and abs(percent) >= 50 and price >= 100:
        raise AssertionError(result)
