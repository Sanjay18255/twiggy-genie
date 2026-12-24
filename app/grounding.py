"""Checks that prices Genie mentions really came from a tool, so an invented dish never reaches the user."""
import re

_PRICE = re.compile(r"(?:₹|\brs\.?|\binr)\s*(\d[\d,]*)|(\d[\d,]*)\s*(?:rupees|rs\b)", re.I)
_TOTALS = {"total", "subtotal", "line_total", "unit_price", "delivery_fee", "taxes", "budget"}


def prices_in(text: str) -> list[int]:
    return [int((a or b).replace(",", "")) for a, b in _PRICE.findall(text)]


class Facts:
    def __init__(self, *texts: str):
        self.dishes: dict[int, set[str]] = {}  # price -> dish names at that price
        self.numbers: set[int] = set()         # totals, and amounts already said in the conversation
        for t in texts:
            self.numbers.update(int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", t))

    def learn(self, data) -> None:
        """Take in a tool result."""
        if isinstance(data, list):
            for x in data:
                self.learn(x)
        elif isinstance(data, dict):
            if "name" in data and "price" in data:
                self.dishes.setdefault(data["price"], set()).add(data["name"].split(" (")[0].lower())
            self.numbers.update(v for k, v in data.items() if k in _TOTALS and isinstance(v, int))
            for v in data.values():
                self.learn(v)
        elif isinstance(data, str):
            self.numbers.update(prices_in(data))

    def supports(self, line: str) -> bool:
        """Every price in the line is a known amount, or the price of a found dish that the line names."""
        low = line.lower()
        return all(p in self.numbers or any(name in low for name in self.dishes.get(p, ())) for p in prices_in(line))
