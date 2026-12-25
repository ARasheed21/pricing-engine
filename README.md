# pricing-engine

Suggests a price from facts and rules, and says why. It is a small, pure Python package: no
database, no network, no clock of its own and no dependencies. The same facts always give the same
answer.

It knows nothing about what you sell. You describe your business in a **policy**, and the engine
adds up the reasons, keeps the price inside your limits, and rounds it to a price people expect.

## Example: a shop

A shop raises a price when stock runs out fast, and never sells under a 20% margin.

```python
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from pricing_engine import Band, Policy, Signal, Step, Suggestion, recommend


@dataclass(frozen=True)
class Product:  # your facts: anything, as long as it has a price and a currency
    price: Decimal
    currency: str
    cost: Decimal
    stock: int
    sold_last_30_days: int


def out_of_stock(product: Product, now: datetime) -> str | None:
    return "out_of_stock" if product.stock <= 0 else None


def selling_fast(product: Product, now: datetime) -> Signal | None:
    if product.stock * 30 >= product.sold_last_30_days * 14:
        return None
    values = {"sold": product.sold_last_30_days, "stock": product.stock}
    return Signal("selling_fast", Decimal(8), values)


def margin(product: Product, now: datetime) -> Band:
    return Band("margin", low=product.cost / Decimal("0.80"))


SHOP = Policy[Product](
    version="shop-1",
    blocks=(out_of_stock,),
    groups=((selling_fast,),),
    limits=(margin,),
    steps=(Step(below=Decimal(20), size=Decimal("0.50")), Step(below=None, size=Decimal(1))),
    messages={
        "out_of_stock": "There is nothing left to sell.",
        "selling_fast": "{sold} were sold in 30 days and only {stock} are left.",
        "no_rule": "It sells at a normal speed.",
        "cancelled_out": "The reasons cancel each other out.",
        "limit": "The price is already at its limit.",
        "too_small": "The price is already about right.",
    },
)

lamp = Product(Decimal(50), "USD", cost=Decimal(30), stock=10, sold_last_30_days=40)
result = recommend(lamp, SHOP, datetime.now(UTC))

if isinstance(result, Suggestion):
    print(result.price, result.currency)
    print(result.reasons[0].message)
else:
    print(result.message)
```

```text
54 USD
40 were sold in 30 days and only 10 are left.
```

[tests/shop.py](tests/shop.py) is the longer version, which also cuts prices.

## A policy

| Part | What it is |
| --- | --- |
| `blocks` | Functions that return a code to stop, for example when nothing is left. The first one ends it |
| `groups` | Lists of rules. A rule returns a `Signal` (a change in percent, with a code) or `None`. In each group only the first rule that answers counts, and the groups are added up |
| `limits` | Functions that return a `Band` with a lowest price, a highest price or both, or `None`. All of them apply |
| `steps` | How prices are rounded: `Step(below=Decimal(20), size=Decimal("0.50"))` means multiples of 0.50 below 20. The last step has `below=None` |
| `messages` | One sentence per code. A signal's `values` fill the `{placeholders}`; the sentences of blocks and of the engine have none |
| `min_change_percent` | Smaller changes are not worth suggesting. 3 unless you set it |
| `lasts` | How long a suggestion is good for. 48 hours unless you set it |

A policy that can't work raises `PolicyError` when it is made: steps that leave a gap, or a missing
sentence for one of the engine's own codes. A missing sentence for a code of your own raises it when
that code is used, so test every rule once.

## How a price is found

1. A block stops it.
2. The rules add up to one percentage. Without an answer the reason is `no_rule`, and when they add
   up to 0 it is `cancelled_out`.
3. The limits shorten the change. They never make it bigger, and never turn a raise into a cut or a
   cut into a raise: when they leave no room, the reason is `limit`.
4. The price is rounded to the nearest step, half up. When that is outside the limits, it goes one
   step back inside.
5. A change that is too small, or that rounds away, gives `too_small`.

Rounding can make a change a little bigger than the rules asked for, by less than one step. Choose
steps that are small compared with the prices, or add a limit on the biggest change.

The answer is a `Suggestion` or a `NoSuggestion` with a reason and its sentence. In a suggestion,
`limited_by` names the limits that shortened the change, and `evidence` is `"good"` when at least two
groups point the way the price moves, otherwise `"limited"`.

## What it doesn't do

- **Save:** it never writes a price or remembers a suggestion.
- **Collect:** you bring the facts. It can't tell whether they are true or up to date.
- **Decide:** a suggestion is for a person, or for code of yours that has the last word.

The percentages are your rules. The engine doesn't predict sales and doesn't learn.

## Install a version

Each version is a file on the [releases page](https://github.com/ARasheed21/pricing-engine/releases).
Python 3.12 or newer:

```sh
uv add "pricing-engine @ https://github.com/ARasheed21/pricing-engine/releases/download/v0.1.0/pricing_engine-0.1.0-py3-none-any.whl"
```

## Work on it

```sh
uv sync
uv run pytest
uv run ruff check && uv run ruff format --check && uv run mypy
```

To release: change the version with `uv version 0.2.0`, merge that to `main`, then push the tag
`v0.2.0`. The release is made only when the tag matches the version and all checks pass.
