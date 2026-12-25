from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal, localcontext
from importlib.metadata import version
from zoneinfo import ZoneInfo

import pytest

from example import MESSAGES, NOW, POLICY, Facts, always
from pricing_engine import Band, NoSuggestion, PolicyError, Reason, Step, Suggestion, recommend


def D(value: str | int) -> Decimal:
    return Decimal(value)


def suggest(facts: Facts) -> Suggestion:
    result = recommend(facts, POLICY, NOW)
    assert isinstance(result, Suggestion), result
    return result


def refuse(facts: Facts) -> NoSuggestion:
    result = recommend(facts, POLICY, NOW)
    assert isinstance(result, NoSuggestion), result
    return result


# The table in the plan.


def test_two_reasons_to_raise() -> None:
    result = suggest(Facts(D(120), D(10), D(5), earlier=D(120), lowest=D(90)))
    assert result == Suggestion(
        price=D(135),
        current=D(120),
        currency="USD",
        reasons=(
            Reason("demand", D(10), "15 of 20 are sold."),
            Reason("others", D(5), "Others charge about $150."),
        ),
        limited_by=(),
        evidence="good",
        engine_version=version("pricing-engine"),
        policy_version="test-1",
        expires_at=NOW + timedelta(hours=48),
    )


def test_rounding_goes_up_when_the_limit_allows_it() -> None:
    assert suggest(Facts(D(120), D(10), D(5), earlier=D(125), lowest=D(90))).price == 140


def test_reasons_against_each_other_give_limited_evidence() -> None:
    result = suggest(Facts(D(180), D(10), D(-5), earlier=D(180)))
    assert (result.price, result.evidence) == (D(190), "limited")


def test_a_cut_stops_at_the_lowest_price() -> None:
    result = suggest(Facts(D(80), D(-10), earlier=D(80), lowest=D(75)))
    assert (result.price, result.limited_by) == (D(75), ("lowest_price",))


def test_a_limit_never_turns_a_raise_into_a_cut() -> None:
    """The price was doubled by hand: 115 is the most, but 200 isn't cut."""
    assert refuse(Facts(D(200), D(10), earlier=D(100))) == NoSuggestion("limit", MESSAGES["limit"])


def test_a_limit_never_turns_a_cut_into_a_raise() -> None:
    """The price was halved by hand: 85 is the least, but 50 isn't raised."""
    assert refuse(Facts(D(50), D(-10), earlier=D(100))).reason == "limit"
    assert refuse(Facts(D(60), D(-10), lowest=D(70))).reason == "limit"


def test_reasons_that_cancel_out() -> None:
    assert refuse(Facts(D(120), D(5), D(-5), earlier=D(120))).reason == "cancelled_out"


# Blocks and rules.


def test_a_block_comes_before_everything_else() -> None:
    expected = NoSuggestion("closed", "Nothing can be sold now.")
    assert refuse(Facts(D(120), D(10), closed=True)) == expected
    assert refuse(Facts(D(120), closed=True)) == expected


def test_no_rule_answers() -> None:
    assert refuse(Facts(D(120))) == NoSuggestion("no_rule", "No rule applies.")


def test_only_the_first_rule_of_a_group_that_answers_counts() -> None:
    messages = {**MESSAGES, "first": "First.", "second": "Second."}
    policy = replace(
        POLICY,
        groups=((lambda facts, now: None, always("first", 10), always("second", 5)),),
        messages=messages,
    )
    result = recommend(Facts(D(100)), policy, NOW)
    assert isinstance(result, Suggestion)
    assert [reason.code for reason in result.reasons] == ["first"]
    assert result.price == 110


def test_evidence_counts_only_the_groups_that_point_the_way_the_price_moves() -> None:
    """One strong reason to raise beats two weak ones to cut, but it stands alone."""
    policy = replace(
        POLICY,
        groups=((always("up", 20),), (always("down", -2),), (always("down", -2),)),
        messages={**MESSAGES, "up": "Up.", "down": "Down."},
    )
    result = recommend(Facts(D(100)), policy, NOW)
    assert isinstance(result, Suggestion)
    assert (result.price, result.evidence) == (D(115), "limited")


# Limits.


def test_only_the_tightest_limit_is_named() -> None:
    policy = replace(
        POLICY,
        limits=(
            lambda facts, now: Band("wide", high=D(118)),
            lambda facts, now: Band("tight", high=D(110)),
            lambda facts, now: None,
        ),
    )
    result = recommend(Facts(D(100), D(20)), policy, NOW)
    assert isinstance(result, Suggestion)
    assert (result.price, result.limited_by) == (D(110), ("tight",))


@pytest.mark.parametrize(
    ("price", "percent"),
    [
        pytest.param(50, 5, id="halved by hand, a small raise isn't one to 85"),
        pytest.param(50, 10, id="halved by hand, a raise isn't one to 85"),
        pytest.param(200, -5, id="doubled by hand, a small cut isn't one to 115"),
        pytest.param(200, -10, id="doubled by hand, a cut isn't one to 115"),
    ],
)
def test_a_limit_never_makes_a_change_bigger(price: int, percent: int) -> None:
    assert refuse(Facts(D(price), D(percent), earlier=D(100))).reason == "limit"


def test_a_lowest_price_above_the_target_never_makes_a_raise_bigger() -> None:
    assert refuse(Facts(D(100), D(5), lowest=D(110))).reason == "limit"
    assert suggest(Facts(D(100), D(10), lowest=D(110))).price == 110


def test_a_price_already_at_its_limit() -> None:
    assert refuse(Facts(D(100), D(-10), lowest=D(100))).reason == "limit"
    assert refuse(Facts(D(115), D(10), earlier=D(100))).reason == "limit"


def test_only_the_tightest_lowest_price_is_named() -> None:
    policy = replace(
        POLICY,
        limits=(
            lambda facts, now: Band("wide", low=D(85)),
            lambda facts, now: Band("tight", low=D(90)),
        ),
    )
    result = recommend(Facts(D(100), D(-20)), policy, NOW)
    assert isinstance(result, Suggestion)
    assert (result.price, result.limited_by) == (D(90), ("tight",))


def test_limits_that_contradict_each_other_leave_nothing() -> None:
    assert refuse(Facts(D(100), D(10), earlier=D(100), lowest=D(130))).reason == "limit"


# Rounding.


@pytest.mark.parametrize(
    ("price", "percent", "expected"),
    [
        pytest.param("40", 10, "44", id="steps of 1 below 50"),
        pytest.param("45", 10, "50", id="49.50 has steps of 1, and half goes up"),
        pytest.param("50", 5, "55", id="52.50 has steps of 5, and half goes up"),
        pytest.param("180", 10, "200", id="198 has steps of 5"),
        pytest.param("200", 10, "220", id="steps of 10 from 200"),
        pytest.param("19.99", 10, "22", id="cents"),
        pytest.param("50", -10, "45", id="a cut"),
    ],
)
def test_the_price_steps(price: str, percent: int, expected: str) -> None:
    assert suggest(Facts(D(price), D(percent))).price == D(expected)


def test_a_price_is_written_without_an_exponent() -> None:
    policy = replace(POLICY, steps=(Step(None, D("1E+1")),))
    result = recommend(Facts(D("1E+3"), D(10)), policy, NOW)
    assert isinstance(result, Suggestion)
    assert str(result.price) == "1100"


def test_rounding_goes_one_step_back_into_the_limits() -> None:
    """107.10 is nearest to 105, which is under the lowest price."""
    result = suggest(Facts(D(119), D(-10), lowest=D(107)))
    assert (result.price, result.limited_by) == (D(110), ())


def test_no_step_fits_between_the_limits() -> None:
    """The price may be 102 to 104, and the steps are 100 and 105."""
    policy = replace(POLICY, limits=(lambda facts, now: Band("cap", high=D(104)),))
    assert recommend(Facts(D(102), D(10)), policy, NOW) == NoSuggestion("limit", MESSAGES["limit"])


@pytest.mark.parametrize(
    ("price", "percent"),
    [("0.30", 10), ("1.01", 5), ("121", 1), ("1.90", -10), ("119", -1)],
)
def test_a_step_too_coarse_for_the_change_gives_no_suggestion(price: str, percent: int) -> None:
    """The nearest step is behind the current price. The next one is much more than was asked."""
    assert refuse(Facts(D(price), D(percent))).reason == "too_small"


def test_an_edge_belongs_to_the_higher_step() -> None:
    policy = replace(POLICY, steps=(Step(D(55), D(4)), Step(None, D(10))))
    result = recommend(Facts(D(50), D(10)), policy, NOW)
    assert isinstance(result, Suggestion)
    assert result.price == 60


def test_a_cut_never_reaches_0() -> None:
    assert refuse(Facts(D("0.40"), D(-10))).reason == "limit"
    assert refuse(Facts(D(40), D(-100))).reason == "limit"
    assert refuse(Facts(D(40), D(-150))).reason == "limit"


# Too small.


def test_a_change_of_exactly_the_smallest_percent_is_enough() -> None:
    policy = replace(POLICY, steps=(Step(None, D("0.01")),))
    enough = recommend(Facts(D(100), D(3)), policy, NOW)
    assert isinstance(enough, Suggestion)
    assert enough.price == 103
    policy = replace(policy, min_change_percent=D("3.01"))
    assert recommend(Facts(D(100), D(3)), policy, NOW) == NoSuggestion(
        "too_small", MESSAGES["too_small"]
    )


def test_rounding_back_to_the_current_price_is_no_suggestion() -> None:
    assert refuse(Facts(D(120), D(1))).reason == "too_small"


# What is given wrongly.


@pytest.mark.parametrize("price", ["0", "-5", "NaN", "Infinity"])
def test_a_price_must_be_above_0(price: str) -> None:
    with pytest.raises(ValueError, match="price"):
        recommend(Facts(D(price), D(10), closed=True), POLICY, NOW)


def test_now_needs_a_time_zone() -> None:
    with pytest.raises(ValueError, match="time zone"):
        recommend(Facts(D(120), D(10)), POLICY, datetime(2026, 12, 25, 12, 0))


def test_a_code_without_a_message_is_an_error_in_the_policy() -> None:
    policy = replace(POLICY, groups=((always("forgotten", 10),),))
    with pytest.raises(PolicyError, match="forgotten"):
        recommend(Facts(D(120)), policy, NOW)
    policy = replace(POLICY, blocks=(lambda facts, now: "forgotten",))
    with pytest.raises(PolicyError, match="forgotten"):
        recommend(Facts(D(120)), policy, NOW)


def test_a_message_with_an_unknown_placeholder_is_an_error_in_the_policy() -> None:
    policy = replace(POLICY, messages={**MESSAGES, "demand": "{sold} of {places}"})
    with pytest.raises(PolicyError, match="demand"):
        recommend(Facts(D(120), D(10)), policy, NOW)


# The same everywhere.


def test_the_end_is_48_real_hours_later_and_in_utc() -> None:
    """New York's clocks go forward on 14 March 2027, in between."""
    now = datetime(2027, 3, 13, 12, 0, tzinfo=ZoneInfo("America/New_York"))
    result = recommend(Facts(D(120), D(10)), POLICY, now)
    assert isinstance(result, Suggestion)
    assert result.expires_at == datetime(2027, 3, 15, 17, 0, tzinfo=UTC)
    assert result.expires_at.tzinfo is UTC


def test_the_callers_decimal_settings_change_nothing() -> None:
    facts = Facts(D("1234567.89"), D(20), earlier=D("1234567.89"))
    expected = suggest(facts)
    with localcontext(prec=3):
        assert suggest(facts) == expected
