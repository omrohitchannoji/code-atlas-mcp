# Checkout fixture answer key

All paths are relative to `sample_repo/`. Line numbers start at 1 and both ends of a range are included. The source columns omit indentation.

## Symbols

| Location | First source line | Last source line | Qualified name |
| --- | --- | --- | --- |
| `shop/pricing.py:1-2` | `def calculate_total(price: int, quantity: int) -> int:` | `return price * quantity` | shop.pricing.calculate_total |
| `shop/checkout.py:4-7` | `class Checkout:` | `return calculate_total(price, 1)` | shop.checkout.Checkout |
| `shop/checkout.py:5-7` | `@staticmethod` | `return calculate_total(price, 1)` | shop.checkout.Checkout.quote |
| `shop/receipt.py:6-7` | `def receipt_total(price: int, quantity: int) -> int:` | `return pricing.calculate_total(price, quantity)` | shop.receipt.receipt_total |
| `shop/receipt.py:10-11` | `def preview(checkout: Any, price: int) -> int:` | `return checkout.quote(price)` | shop.receipt.preview |
| `shop/broken.py:1-2` | `def default_quantity() -> int:` | `return 1` | shop.broken.default_quantity |

## Calls

| Location | Source line | Caller | Target or candidate | Resolution |
| --- | --- | --- | --- | --- |
| `shop/checkout.py:7` | `return calculate_total(price, 1)` | Checkout.quote | shop.pricing.calculate_total | import_resolved |
| `shop/receipt.py:7` | `return pricing.calculate_total(price, quantity)` | receipt_total | shop.pricing.calculate_total | import_resolved |
| `shop/receipt.py:11` | `return checkout.quote(price)` | preview | shop.checkout.Checkout.quote | name_match |

The two calls to `calculate_total` reach the same function through different imports. In `preview`, the receiver is typed as `Any`, so the method name alone suggests a candidate.

## Imports

| Location | Source line | Destination |
| --- | --- | --- |
| `shop/checkout.py:1` | `from .pricing import calculate_total` | shop/pricing.py (relative) |
| `shop/receipt.py:1` | `from typing import Any` | standard library (external) |
| `shop/receipt.py:3` | `import shop.pricing as pricing` | shop/pricing.py (alias) |

## Scanner and parser expectations

- Include all five Python files under `shop/`. The package marker `shop/__init__.py` is empty and has zero lines.
- The unmatched closing parenthesis on line 5 of `shop/broken.py` should produce a parse error. Keep the complete function above it.
- Skip the dummy `.env` and prune `venv/`, including `venv/ignored.py`.
