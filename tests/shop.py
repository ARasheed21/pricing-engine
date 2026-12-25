"""A made-up shop. It shows how a pack is written, and that the engine knows no business.

The README explains this file. The numbers are examples, not advice.
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from pricing_engine import Band, Policy, Signal, Step

LOWEST_MARGIN = Decimal("0.20")


@dataclass(frozen=True)
class Product:
    price: Decimal
    currency: str
    cost: Decimal
    stock: int
    sold_last_30_days: int


def out_of_stock(product: Product, now: datetime) -> str | None:
    return "out_of_stock" if product.stock <= 0 else None


def selling_fast(product: Product, now: datetime) -> Signal | None:
    """The stock lasts less than two weeks."""
    if product.stock * 30 >= product.sold_last_30_days * 14:
        return None
    return Signal(
        "selling_fast",
        Decimal(8),
        {"sold": product.sold_last_30_days, "stock": product.stock},
    )


def selling_slowly(product: Product, now: datetime) -> Signal | None:
    """The stock lasts more than half a year."""
    if product.stock <= product.sold_last_30_days * 6:
        return None
    return Signal(
        "selling_slowly",
        Decimal(-10),
        {"sold": product.sold_last_30_days, "stock": product.stock},
    )


def margin(product: Product, now: datetime) -> Band:
    return Band("margin", low=product.cost / (1 - LOWEST_MARGIN))


SHOP: Policy[Product] = Policy(
    version="shop-1",
    blocks=(out_of_stock,),
    groups=((selling_fast, selling_slowly),),
    limits=(margin,),
    steps=(Step(Decimal(20), Decimal("0.50")), Step(None, Decimal(1))),
    messages={
        "out_of_stock": "There is nothing left to sell.",
        "selling_fast": "{sold} were sold in 30 days and only {stock} are left.",
        "selling_slowly": "Only {sold} were sold in 30 days and {stock} are left.",
        "no_rule": "It sells at a normal speed.",
        "cancelled_out": "The reasons cancel each other out.",
        "limit": "The price is already at its limit.",
        "too_small": "The price is already about right.",
    },
)
