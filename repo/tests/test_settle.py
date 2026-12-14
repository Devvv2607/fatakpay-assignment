from decimal import Decimal

import pytest

from splitpot import SettlementError, Transfer, settle


def test_settle_simple_two_party():
    balances = {
        "alice": Decimal("50.00"),
        "bob": Decimal("-50.00"),
    }
    transfers = settle(balances)
    assert len(transfers) == 1
    assert transfers[0] == Transfer(frm="bob", to="alice", amount=Decimal("50.00"))


def test_settle_three_party():
    balances = {
        "alice": Decimal("30.00"),
        "bob": Decimal("-10.00"),
        "carol": Decimal("-20.00"),
    }
    transfers = settle(balances)
    assert len(transfers) <= 2
    # Verify all transfers are valid
    for t in transfers:
        assert t.amount > 0
        assert t.amount == t.amount.quantize(Decimal("0.01"))


def test_settle_ignores_zero_balances():
    balances = {
        "alice": Decimal("50.00"),
        "bob": Decimal("-50.00"),
        "carol": Decimal("0.00"),
    }
    transfers = settle(balances)
    assert len(transfers) == 1
    assert transfers[0] == Transfer(frm="bob", to="alice", amount=Decimal("50.00"))


def test_settle_all_zero_balances():
    balances = {
        "alice": Decimal("0.00"),
        "bob": Decimal("0.00"),
    }
    transfers = settle(balances)
    assert transfers == []


def test_settle_empty_balances():
    balances = {}
    transfers = settle(balances)
    assert transfers == []


def test_settle_raises_on_non_zero_sum():
    balances = {
        "alice": Decimal("50.00"),
        "bob": Decimal("-40.00"),
    }
    with pytest.raises(SettlementError):
        settle(balances)


def test_settle_raises_on_float_value():
    balances = {
        "alice": 50.0,
        "bob": -50.0,
    }
    with pytest.raises(TypeError):
        settle(balances)


def test_settle_tie_breaking_by_name():
    # Both debtors owe the same amount - should break tie alphabetically
    balances = {
        "alice": Decimal("100.00"),
        "zara": Decimal("-50.00"),
        "bob": Decimal("-50.00"),
    }
    transfers = settle(balances)
    # bob comes before zara alphabetically, so bob should pay first
    assert len(transfers) == 2
    assert transfers[0].frm == "bob"
    assert transfers[1].frm == "zara"


def test_settle_complex_scenario():
    balances = {
        "alice": Decimal("150.00"),
        "bob": Decimal("-30.00"),
        "carol": Decimal("-50.00"),
        "dave": Decimal("-70.00"),
    }
    transfers = settle(balances)
    # Should have at most 3 transfers (n-1 where n=4 non-zero balances)
    assert len(transfers) <= 3
    
    # Verify all amounts have exactly 2 decimal places
    for t in transfers:
        assert t.amount > 0
        assert t.amount == t.amount.quantize(Decimal("0.01"))
    
    # Verify settlement is correct - reconstruct balances
    final_balances = {name: bal for name, bal in balances.items()}
    for t in transfers:
        final_balances[t.frm] += t.amount
        final_balances[t.to] -= t.amount
    
    for bal in final_balances.values():
        assert bal == Decimal("0.00")


def test_settle_with_paise():
    balances = {
        "alice": Decimal("33.33"),
        "bob": Decimal("-33.33"),
    }
    transfers = settle(balances)
    assert len(transfers) == 1
    assert transfers[0].amount == Decimal("33.33")


def test_settle_order_independence():
    # Result should not depend on input dict order
    balances1 = {
        "alice": Decimal("100.00"),
        "bob": Decimal("-50.00"),
        "carol": Decimal("-50.00"),
    }
    balances2 = {
        "carol": Decimal("-50.00"),
        "alice": Decimal("100.00"),
        "bob": Decimal("-50.00"),
    }
    transfers1 = settle(balances1)
    transfers2 = settle(balances2)
    assert transfers1 == transfers2
