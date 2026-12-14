"""How the cards show a receipt's numbers: one rounding, used by the build and by the check.

A score or an interval bound is taken from the receipt as it is written there (its decimal text, e.g. 0.5225) and
rounded once, half up, to 3 places (0.523). Float formatting would round the binary value instead and could give
0.522; this way the card always matches the receipt.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal


def card_decimal(x: float) -> str:
    """The receipt's number to 3 places: its shortest decimal form (repr), rounded half up."""
    return str(Decimal(repr(x)).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))


def accuracy_cell(value: float, low: float, high: float) -> str:
    """The results card's accuracy cell: the score and its 95% Wilson interval, as the receipt gives them."""
    return f"{card_decimal(value)} ({card_decimal(low)} to {card_decimal(high)})"
