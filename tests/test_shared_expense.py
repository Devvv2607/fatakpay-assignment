from decimal import Decimal

import pytest

from splitpot import Ledger


def test_leftover_paise_go_alphabetically():
    ledger = Ledger()
    ledger.add_shared_expense("dev", "100.01", ["chet", "asha", "bina"])
    assert ledger.balances() == {
        "dev": Decimal("100.01"),
        "asha": Decimal("-33.34"),
        "bina": Decimal("-33.34"),
        "chet": Decimal("-33.33"),
    }


def test_payer_can_be_a_participant():
    ledger = Ledger()
    ledger.add_shared_expense("asha", 90, ["asha", "bina", "chet"])
    assert ledger.balances() == {
        "asha": Decimal("60.00"),
        "bina": Decimal("-30.00"),
        "chet": Decimal("-30.00"),
    }


@pytest.mark.parametrize(
    ("amount", "participants"),
    [("0", ["a"]), ("-5", ["a"]), ("10", []), ("10", ["a", "a"])],
)
def test_bad_expense_is_rejected_without_changing_balances(amount, participants):
    ledger = Ledger()
    with pytest.raises(ValueError):
        ledger.add_shared_expense("p", amount, participants)
    assert ledger.balances() == {}


def test_float_expense_is_rejected():
    with pytest.raises(TypeError):
        Ledger().add_shared_expense("a", 10.5, ["b"])
