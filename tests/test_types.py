from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

import pytest

from pricing_engine import Band, Policy, PolicyError, Signal, Step

MESSAGES = {
    "no_rule": "No rule applies.",
    "cancelled_out": "The reasons cancel each other out.",
    "limit": "The limits leave no room.",
    "too_small": "The change is too small.",
}


@dataclass(frozen=True)
class Facts:
    price: Decimal
    currency: str = "USD"


def policy(
    *,
    version: str = "1",
    steps: tuple[Step, ...] = (Step(None, Decimal(1)),),
    messages: Mapping[str, str] = MESSAGES,
    min_change_percent: Decimal = Decimal(3),
    lasts: timedelta = timedelta(hours=48),
) -> Policy[Facts]:
    return Policy(
        version=version,
        blocks=(),
        groups=(),
        limits=(),
        steps=steps,
        messages=messages,
        min_change_percent=min_change_percent,
        lasts=lasts,
    )


def test_a_policy_has_the_documented_defaults() -> None:
    made: Policy[Facts] = Policy(
        version="1",
        blocks=(),
        groups=(),
        limits=(),
        steps=(Step(Decimal(50), Decimal(1)), Step(None, Decimal(5))),
        messages=MESSAGES,
    )
    assert made.min_change_percent == Decimal(3)
    assert made.lasts == timedelta(hours=48)


@pytest.mark.parametrize(
    "steps",
    [
        pytest.param((), id="no steps"),
        pytest.param((Step(Decimal(50), Decimal(1)),), id="nothing for prices above 50"),
        pytest.param(
            (
                Step(Decimal(200), Decimal(5)),
                Step(Decimal(50), Decimal(1)),
                Step(None, Decimal(10)),
            ),
            id="descending",
        ),
        pytest.param(
            (Step(Decimal(50), Decimal(1)), Step(Decimal(50), Decimal(5)), Step(None, Decimal(10))),
            id="the same edge twice",
        ),
        pytest.param((Step(None, Decimal(1)), Step(None, Decimal(5))), id="two open ends"),
        pytest.param((Step(None, Decimal(0)),), id="size 0"),
        pytest.param((Step(None, Decimal(-1)),), id="negative size"),
        pytest.param((Step(None, Decimal("NaN")),), id="size is not a number"),
        pytest.param((Step(None, Decimal("Infinity")),), id="endless size"),
        pytest.param(
            (Step(Decimal("NaN"), Decimal(1)), Step(None, Decimal(5))), id="edge is not a number"
        ),
    ],
)
def test_a_policy_refuses_steps_that_leave_a_price_without_a_step(steps: tuple[Step, ...]) -> None:
    with pytest.raises(PolicyError, match="step"):
        policy(steps=steps)


@pytest.mark.parametrize("code", MESSAGES)
def test_a_policy_refuses_a_missing_message(code: str) -> None:
    with pytest.raises(PolicyError, match=code):
        policy(messages={key: text for key, text in MESSAGES.items() if key != code})


@pytest.mark.parametrize("code", MESSAGES)
def test_a_policy_refuses_a_placeholder_that_the_engine_never_fills(code: str) -> None:
    with pytest.raises(PolicyError, match=code):
        policy(messages={**MESSAGES, code: "At most {price}."})


@pytest.mark.parametrize("percent", ["0", "-1", "NaN", "Infinity"])
def test_a_policy_refuses_a_smallest_change_that_is_not_above_0(percent: str) -> None:
    with pytest.raises(PolicyError, match="min_change_percent"):
        policy(min_change_percent=Decimal(percent))


def test_a_policy_refuses_suggestions_that_end_at_once() -> None:
    with pytest.raises(PolicyError, match="lasts"):
        policy(lasts=timedelta(0))


def test_a_policy_refuses_an_empty_version() -> None:
    with pytest.raises(PolicyError, match="version"):
        policy(version="")


def test_changing_the_messages_afterwards_does_not_change_the_policy() -> None:
    messages = dict(MESSAGES)
    made = policy(messages=messages)
    del messages["limit"]
    assert made.messages["limit"] == MESSAGES["limit"]


@pytest.mark.parametrize("percent", ["NaN", "Infinity"])
def test_a_signal_refuses_a_percent_that_is_not_a_number(percent: str) -> None:
    with pytest.raises(ValueError, match="percent"):
        Signal("busy", Decimal(percent), {})


def test_a_band_refuses_edges_that_are_not_numbers() -> None:
    with pytest.raises(ValueError, match="margin"):
        Band("margin", low=Decimal("NaN"))
    with pytest.raises(ValueError, match="margin"):
        Band("margin", high=Decimal("Infinity"))
