"""From facts to a suggested price, or to the reason why there is none."""

from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Context, Decimal, localcontext
from importlib.metadata import version
from typing import Literal

from pricing_engine.types import (
    Band,
    HasPrice,
    NoSuggestion,
    Policy,
    PolicyError,
    Reason,
    Signal,
    Step,
    Suggestion,
)

ENGINE_VERSION = version("pricing-engine")


def recommend[F: HasPrice](facts: F, policy: Policy[F], now: datetime) -> Suggestion | NoSuggestion:
    """Suggest a price for these facts. The same arguments always give the same answer.

    Raises ValueError when the price isn't above 0 or `now` has no time zone, and PolicyError
    when a rule or block uses a code whose message is missing or can't be filled in.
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
        return NoSuggestion(code, _message(policy.messages, code, {}))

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
    bands = [band for limit in policy.limits if (band := limit(facts, now)) is not None]
    low, high = _allowed(bands, current, raising=total > 0)
    if low is not None and high is not None and low > high:
        return none("limit")

    target = current * (100 + total) / 100
    wanted = target
    if low is not None:
        wanted = max(wanted, low)
    if high is not None:
        wanted = min(wanted, high)
    price = _round_inside(wanted, policy.steps, low, high)
    if price is None:
        return none("limit")
    if abs(price - current) * 100 < policy.min_change_percent * current:
        return none("too_small")

    same_direction = [signal for signal in signals if signal.percent * total > 0]
    evidence: Literal["good", "limited"] = "good" if len(same_direction) >= 2 else "limited"
    return Suggestion(
        price=price,
        current=current,
        currency=facts.currency,
        reasons=tuple(
            Reason(
                signal.code,
                signal.percent,
                _message(policy.messages, signal.code, signal.values),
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


def _allowed(
    bands: list[Band], current: Decimal, *, raising: bool
) -> tuple[Decimal | None, Decimal | None]:
    """All bands together, and only the side of the current price that the rules point to."""
    lows = [band.low for band in bands if band.low is not None]
    highs = [band.high for band in bands if band.high is not None]
    (lows if raising else highs).append(current)
    return max(lows, default=None), min(highs, default=None)


def _round_inside(
    wanted: Decimal, steps: tuple[Step, ...], low: Decimal | None, high: Decimal | None
) -> Decimal | None:
    """The nearest price step, or the next one when the nearest is outside the allowed range."""
    if wanted <= 0:
        return None
    size = next(step.size for step in steps if step.below is None or wanted < step.below)
    # Counting whole steps is exact, a division may not be.
    count, rest = divmod(wanted, size)
    if rest * 2 >= size:
        count += 1
    price = count * size
    if high is not None and price > high:
        price -= size
    elif price <= 0 or (low is not None and price < low):
        price += size
    if price <= 0 or (low is not None and price < low) or (high is not None and price > high):
        return None
    # 1.1E+2 becomes 110: the same number, but callers may show or save it as text.
    return price.quantize(Decimal(1)) if price == price.to_integral_value() else price


def _limited_by(bands: list[Band], target: Decimal, wanted: Decimal) -> tuple[str, ...]:
    if wanted == target:
        return ()
    if wanted > target:
        return tuple(band.code for band in bands if band.low == wanted)
    return tuple(band.code for band in bands if band.high == wanted)


def _message(messages: Mapping[str, str], code: str, values: Mapping[str, str | int]) -> str:
    try:
        template = messages[code]
    except KeyError:
        raise PolicyError(f"The message for {code!r} is missing") from None
    try:
        return template.format_map(values)
    except (LookupError, ValueError, AttributeError, TypeError) as error:
        raise PolicyError(f"The message for {code!r} can't be filled in: {error!r}") from error
