from decimal import Decimal

import pytest

from splitpot import SettlementError, Transfer, settle


def money(**balances: str) -> dict[str, Decimal]:
    return {name: Decimal(value) for name, value in balances.items()}


def test_largest_debtor_pays_largest_creditor_first():
    result = settle(money(asha="70", bina="30", chet="-60", dev="-40"))
    assert result == [
        Transfer("chet", "asha", Decimal("60.00")),
        Transfer("dev", "bina", Decimal("30.00")),
        Transfer("dev", "asha", Decimal("10.00")),
    ]


def test_ties_break_by_name_regardless_of_input_order():
    balances = money(zed="-10", amy="-10", yan="10", bob="10")
    expected = [
        Transfer("amy", "bob", Decimal("10.00")),
        Transfer("zed", "yan", Decimal("10.00")),
    ]
    assert settle(balances) == expected
    assert settle(dict(reversed(balances.items()))) == expected


def test_amounts_have_two_decimal_places():
    [transfer] = settle(money(a="5", b="-5"))
    assert str(transfer.amount) == "5.00"


@pytest.mark.parametrize("balances", [{}, money(a="0", b="0.00")])
def test_nothing_to_settle(balances):
    assert settle(balances) == []


def test_zero_balances_are_ignored():
    result = settle(money(a="1", b="0", c="-1"))
    assert result == [Transfer("c", "a", Decimal("1.00"))]


@pytest.mark.parametrize("balances", [money(a="10", b="-9.99"), money(a="10.004", b="-10")])
def test_non_zero_sum_is_rejected(balances):
    with pytest.raises(SettlementError):
        settle(balances)


def test_fractions_of_a_paisa_are_rejected():
    with pytest.raises(ValueError):
        settle(money(a="0.015", b="-0.005", c="-0.01"))


@pytest.mark.parametrize("value", [0.0, 1.5])
def test_float_is_rejected(value):
    with pytest.raises(TypeError):
        settle({"a": Decimal("1"), "b": Decimal("-1"), "c": value})
