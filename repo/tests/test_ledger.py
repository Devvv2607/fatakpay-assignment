from decimal import Decimal

import pytest

from splitpot import Ledger, to_money


def test_buyin_and_cashout_balance():
    ledger = Ledger()
    ledger.add_buyin("asha", "500")
    ledger.add_cashout("asha", "820.50")
    assert ledger.balances() == {"asha": Decimal("320.50")}


def test_float_money_is_rejected():
    with pytest.raises(TypeError):
        to_money(10.5)


def test_buyin_must_be_positive():
    with pytest.raises(ValueError):
        Ledger().add_buyin("ravi", "0")
