"""What a caller gives the engine, and what it gets back."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from types import MappingProxyType
from typing import Literal, Protocol

ENGINE_CODES = ("no_rule", "cancelled_out", "limit", "too_small")
"""The engine's own reasons for not suggesting a price. Every policy has a sentence for each."""


class PolicyError(ValueError):
    """The policy itself is wrong, whatever the facts are."""


class HasPrice(Protocol):
    """All the engine needs to know about the facts. The rest is between them and the rules."""

    @property
    def price(self) -> Decimal: ...

    @property
    def currency(self) -> str: ...


@dataclass(frozen=True)
class Signal:
    """A rule's answer: change the price by this percentage, for this reason.

    `values` fill the placeholders in the message of the same code.
    """

    code: str
    percent: Decimal
    values: Mapping[str, str | int]

    def __post_init__(self) -> None:
        if not self.percent.is_finite():
            raise ValueError(f"The percent of signal {self.code!r} must be a finite number")


@dataclass(frozen=True)
class Band:
    """A limit's answer: the price stays between these two, both included."""

    code: str
    low: Decimal | None = None
    high: Decimal | None = None

    def __post_init__(self) -> None:
        for edge in (self.low, self.high):
            if edge is not None and not edge.is_finite():
                raise ValueError(f"The edges of band {self.code!r} must be finite numbers or None")


@dataclass(frozen=True)
class Step:
    """Prices below `below` are multiples of `size`. `None` means every higher price."""

    below: Decimal | None
    size: Decimal


type Rule[F] = Callable[[F, datetime], Signal | None]
type Block[F] = Callable[[F, datetime], str | None]
type Limit[F] = Callable[[F, datetime], Band | None]


@dataclass(frozen=True)
class Policy[F: HasPrice]:
    """Everything that is specific to one kind of business.

    - `blocks`: the first one that returns a code stops the suggestion.
    - `groups`: in each group only the first rule that answers counts.
    - `limits`: every band applies at once.
    - `steps`: the price steps, from cheap to expensive.
    - `messages`: one sentence per code, for the rules, the blocks and `ENGINE_CODES`. Only the
      sentences of rules can have placeholders.
    """

    version: str
    blocks: tuple[Block[F], ...]
    groups: tuple[tuple[Rule[F], ...], ...]
    limits: tuple[Limit[F], ...]
    steps: tuple[Step, ...]
    messages: Mapping[str, str]
    min_change_percent: Decimal = Decimal(3)
    lasts: timedelta = timedelta(hours=48)

    def __post_init__(self) -> None:
        if not self.version:
            raise PolicyError("version must not be empty")
        _check_steps(self.steps)
        missing = [code for code in ENGINE_CODES if code not in self.messages]
        if missing:
            raise PolicyError(f"messages are missing for: {', '.join(missing)}")
        for code in ENGINE_CODES:
            sentence(self.messages, code, {})
        if not (self.min_change_percent.is_finite() and self.min_change_percent > 0):
            raise PolicyError("min_change_percent must be a number above 0")
        if self.lasts <= timedelta(0):
            raise PolicyError("lasts must be longer than 0")
        # A copy, so that nobody can take a checked message away later.
        object.__setattr__(self, "messages", MappingProxyType(dict(self.messages)))


def _check_steps(steps: tuple[Step, ...]) -> None:
    if not steps or steps[-1].below is not None:
        raise PolicyError("the last step must have below=None, so that every price has a step")
    if any(not (step.size.is_finite() and step.size > 0) for step in steps):
        raise PolicyError("the size of every step must be a number above 0")
    previous = Decimal(0)
    for step in steps[:-1]:
        if step.below is None or not step.below.is_finite() or step.below <= previous:
            raise PolicyError("steps must be in ascending order, and only the last has below=None")
        previous = step.below


def sentence(messages: Mapping[str, str], code: str, values: Mapping[str, str | int]) -> str:
    try:
        template = messages[code]
    except KeyError:
        raise PolicyError(f"The message for {code!r} is missing") from None
    try:
        return template.format_map(values)
    except (LookupError, ValueError, AttributeError, TypeError) as error:
        raise PolicyError(f"The message for {code!r} can't be filled in: {error!r}") from error


@dataclass(frozen=True)
class Reason:
    code: str
    percent: Decimal
    message: str


@dataclass(frozen=True)
class Suggestion:
    price: Decimal
    current: Decimal
    currency: str
    reasons: tuple[Reason, ...]
    limited_by: tuple[str, ...]
    """Codes of the bands that shortened the change."""
    evidence: Literal["good", "limited"]
    """Good: two or more groups of rules point the way the price moves."""
    engine_version: str
    policy_version: str
    expires_at: datetime
    """In UTC."""


@dataclass(frozen=True)
class NoSuggestion:
    reason: str
    message: str
