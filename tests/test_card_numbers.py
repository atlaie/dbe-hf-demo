"""The cards round a receipt's numbers once, half up, from the receipt's own values (tools/card_numbers.py)."""

import pytest

from tools.card_numbers import accuracy_cell, card_decimal


@pytest.mark.parametrize("receipt, card", [
    (0.5225, "0.523"),   # float formatting gives 0.522: 0.5225 is stored just below it
    (0.6365, "0.637"),   # likewise 0.636
    (0.1877, "0.188"), (0.4214, "0.421"), (0.1728, "0.173"), (0.4023, "0.402"), (0.7664, "0.766"), (0.8563, "0.856"),
    (0.6545454545454545, "0.655"), (0.7636363636363637, "0.764"), (0.2909090909090909, "0.291"),
    (0.2727272727272727, "0.273"),
])
def test_one_rounding_half_up_from_the_receipts_value(receipt, card):
    assert card_decimal(receipt) == card


def test_the_cell_is_the_score_and_its_interval():
    assert accuracy_cell(0.6545454545454545, 0.5225, 0.7664) == "0.655 (0.523 to 0.766)"
    assert accuracy_cell(0.7636363636363637, 0.6365, 0.8563) == "0.764 (0.637 to 0.856)"
