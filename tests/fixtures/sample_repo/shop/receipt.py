from typing import Any

import shop.pricing as pricing


def receipt_total(price: int, quantity: int) -> int:
    return pricing.calculate_total(price, quantity)


def preview(checkout: Any, price: int) -> int:
    return checkout.quote(price)
