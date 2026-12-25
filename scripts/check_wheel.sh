#!/bin/sh
# Builds the wheel into dist/, installs it in an empty environment and uses it there.
set -eu

cd "$(dirname "$0")/.."
version=$(uv version --short)
rm -rf dist
uv build --wheel --out-dir dist

empty=$(mktemp -d)
trap 'rm -rf "$empty"' EXIT
uv venv --quiet "$empty/venv"
uv pip install --quiet --python "$empty/venv/bin/python" dist/*.whl

# Away from this folder, so that the installed package is used and not the source.
cp tests/shop.py "$empty/"
cd "$empty"
EXPECTED_VERSION="$version" venv/bin/python - <<'PYTHON'
import os
from datetime import UTC, datetime
from decimal import Decimal
from importlib.resources import files

import pricing_engine
from shop import SHOP, Product

assert "site-packages" in pricing_engine.__file__, pricing_engine.__file__
assert files("pricing_engine").joinpath("py.typed").is_file()
product = Product(Decimal(50), "USD", Decimal(30), stock=10, sold_last_30_days=40)
result = pricing_engine.recommend(product, SHOP, datetime.now(UTC))
assert result.price == 54, result
assert result.engine_version == os.environ["EXPECTED_VERSION"], result
print("The installed file works:", result.engine_version)
PYTHON
