"""From facts to a suggested price, or to the reason why there is none."""

from datetime import UTC, datetime
from decimal import Context, Decimal, localcontext
from importlib.metadata import version
from typing import Literal

from pricing_engine.types import (
    Band,
    HasPrice,
    NoSuggestion,
    Policy,
    Reason,
    Signal,
    Step,
    Suggestion,
    sentence,
)

ENGINE_VERSION = version("pricing-engine")


def recommend[F: HasPrice](facts: F, policy: Policy[F], now: datetime) -> Suggestion | NoSuggestion:
    """Suggest a price for these facts. The same arguments always give the same answer.

    Raises ValueError when the price isn't above 0, `now` has no time zone, or a rule or limit
    makes a Signal or Band without finite numbers. Raises PolicyError when a rule or block uses a
    code whose message is missing or can't be filled in.
    """
    if not (facts.price.is_finite() and facts.price > 0):
        raise ValueError("The price must be a number above 0")
    if now.utcoffset() is None:
        raise ValueError("now must have a time zone")
    # The caller's own decimal settings must not change the result, in the rules either.
    with localcontext(Context(prec=60)):
        return _recommend(facts, policy, now)


def _recommend[F: HasPrice](
    facts: F, policy: Policy[F], now: datetime
) -> Suggestion | NoSuggestion:
    def none(code: str) -> NoSuggestion:
        return NoSuggestion(code, sentence(policy.messages, code, {}))

    for block in policy.blocks:
        blocked = block(facts, now)
        if blocked is not None:
            return none(blocked)

    signals: list[Signal] = []
    for group in policy.groups:
        answers = (rule(facts, now) for rule in group)
        first = next((signal for signal in answers if signal is not None), None)
        if first is not None:
            signals.append(first)
    if not signals:
        return none("no_rule")
    total = sum((signal.percent for signal in signals), Decimal(0))
    if total == 0:
        return none("cancelled_out")

    current = facts.price
    raising = total > 0
    target = current * (100 + total) / 100
    bands = [band for limit in policy.limits if (band := limit(facts, now)) is not None]
    low = max((band.low for band in bands if band.low is not None), default=None)
    high = min((band.high for band in bands if band.high is not None), default=None)
    # A limit shortens a change. It never makes one bigger or turns it around.
    if low is not None and (low > target if raising else low >= current):
        return none("limit")
    if high is not None and (high <= current if raising else high < target):
        return none("limit")
    wanted = target
    if raising and high is not None:
        wanted = min(target, high)
    if not raising and low is not None:
        wanted = max(target, low)
    if wanted <= 0:
        return none("limit")

    size = _step_size(wanted, policy.steps)
    price = _nearest(wanted, size)
    if (price <= current) if raising else (price >= current):
        # The steps are too coarse here: the next one would be far more than the rules asked for.
        return none("too_small")
    if high is not None and price > high:
        price -= size
    elif price <= 0 or (low is not None and price < low):
        price += size
    if not _allowed(price, current, low, high, raising=raising):
        return none("limit")
    if abs(price - current) * 100 < policy.min_change_percent * current:
        return none("too_small")

    same_direction = [signal for signal in signals if signal.percent * total > 0]
    evidence: Literal["good", "limited"] = "good" if len(same_direction) >= 2 else "limited"
    return Suggestion(
        price=_plain(price),
        current=current,
        currency=facts.currency,
        reasons=tuple(
            Reason(
                signal.code,
                signal.percent,
                sentence(policy.messages, signal.code, signal.values),
            )
            for signal in signals
        ),
        limited_by=_limited_by(bands, target, wanted),
        evidence=evidence,
        engine_version=ENGINE_VERSION,
        policy_version=policy.version,
        # In UTC, because adding hours to a local time is wrong when the clocks change.
        expires_at=now.astimezone(UTC) + policy.lasts,
    )


def _step_size(price: Decimal, steps: tuple[Step, ...]) -> Decimal:
    return next(step.size for step in steps if step.below is None or price < step.below)


def _nearest(price: Decimal, size: Decimal) -> Decimal:
    """The nearest multiple of the step, half up. Counting whole steps is exact."""
    count, rest = divmod(price, size)
    if rest * 2 >= size:
        count += 1
    return count * size


def _allowed(
    price: Decimal, current: Decimal, low: Decimal | None, high: Decimal | None, *, raising: bool
) -> bool:
    if price <= 0 or (low is not None and price < low) or (high is not None and price > high):
        return False
    return price > current if raising else price < current


def _plain(price: Decimal) -> Decimal:
    """1.1E+2 becomes 110: the same number, but callers may show or save it as text."""
    return price.quantize(Decimal(1)) if price == price.to_integral_value() else price


def _limited_by(bands: list[Band], target: Decimal, wanted: Decimal) -> tuple[str, ...]:
    if wanted == target:
        return ()
    if wanted > target:
        return tuple(band.code for band in bands if band.low == wanted)
    return tuple(band.code for band in bands if band.high == wanted)
