from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pricing_engine
from pricing_engine import NoSuggestion, Suggestion, recommend
from shop import SHOP, Product

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)


def product(*, cost: str = "30", stock: int, sold: int) -> Product:
    return Product(Decimal(50), "USD", Decimal(cost), stock, sold)


def test_the_shop_raises_a_price() -> None:
    result = recommend(product(stock=10, sold=40), SHOP, NOW)
    assert isinstance(result, Suggestion)
    assert result.price == 54
    assert result.reasons[0].message == "40 were sold in 30 days and only 10 are left."


def test_the_shop_cuts_a_price() -> None:
    result = recommend(product(stock=90, sold=5), SHOP, NOW)
    assert isinstance(result, Suggestion)
    assert (result.price, result.limited_by) == (Decimal(45), ())


def test_the_shop_stops_at_its_margin() -> None:
    result = recommend(product(cost="37.60", stock=90, sold=5), SHOP, NOW)
    assert isinstance(result, Suggestion)
    assert (result.price, result.limited_by) == (Decimal(47), ("margin",))


def test_the_shop_says_nothing_when_the_margin_is_reached() -> None:
    result = recommend(product(cost="45", stock=90, sold=5), SHOP, NOW)
    assert result == NoSuggestion("limit", "The price is already at its limit.")


def test_the_engine_knows_nothing_about_any_business() -> None:
    files = list(Path(pricing_engine.__file__).parent.rglob("*.py"))
    assert len(files) >= 3
    for file in files:
        text = file.read_text(encoding="utf-8").lower()
        for word in ("tour", "hotel", "booking"):
            assert word not in text, f"{file.name} contains {word!r}"
