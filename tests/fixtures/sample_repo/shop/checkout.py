from .pricing import calculate_total


class Checkout:
    @staticmethod
    def quote(price: int) -> int:
        return calculate_total(price, 1)
