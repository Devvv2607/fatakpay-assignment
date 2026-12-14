from decimal import Decimal

import pytest

from splitpot import Ledger


def test_shared_expense_equal_split():
    ledger = Ledger()
    ledger.add_shared_expense("alice", "30.00", ["alice", "bob", "carol"])
    balances = ledger.balances()
    assert balances["alice"] == Decimal("20.00")  # paid 30, owes 10
    assert balances["bob"] == Decimal("-10.00")
    assert balances["carol"] == Decimal("-10.00")


def test_shared_expense_payer_not_participant():
    ledger = Ledger()
    ledger.add_shared_expense("alice", "60.00", ["bob", "carol"])
    balances = ledger.balances()
    assert balances["alice"] == Decimal("60.00")  # paid but didn't participate
    assert balances["bob"] == Decimal("-30.00")
    assert balances["carol"] == Decimal("-30.00")


def test_shared_expense_leftover_paise_distribution():
    ledger = Ledger()
    # 10.00 = 1000 paise split among 3 people
    # 1000 / 3 = 333 base, 1 leftover
    # alice gets 334, bob gets 333, carol gets 333
    ledger.add_shared_expense("dave", "10.00", ["carol", "alice", "bob"])
    balances = ledger.balances()
    assert balances["dave"] == Decimal("10.00")
    # Leftover paisa goes to alice (alphabetically first)
    assert balances["alice"] == Decimal("-3.34")
    assert balances["bob"] == Decimal("-3.33")
    assert balances["carol"] == Decimal("-3.33")


def test_shared_expense_one_participant():
    ledger = Ledger()
    ledger.add_shared_expense("alice", "100.00", ["bob"])
    balances = ledger.balances()
    assert balances["alice"] == Decimal("100.00")
    assert balances["bob"] == Decimal("-100.00")


def test_shared_expense_single_participant_is_payer():
    ledger = Ledger()
    ledger.add_shared_expense("alice", "50.00", ["alice"])
    balances = ledger.balances()
    # Alice pays 50 and owes 50, net is 0
    assert balances["alice"] == Decimal("0.00")


def test_shared_expense_multiple_expenses():
    ledger = Ledger()
    ledger.add_shared_expense("alice", "30.00", ["alice", "bob"])
    ledger.add_shared_expense("bob", "20.00", ["alice", "bob"])
    balances = ledger.balances()
    # Alice: +30 -15 -10 = +5
    # Bob: -15 +20 -10 = -5
    assert balances["alice"] == Decimal("5.00")
    assert balances["bob"] == Decimal("-5.00")


def test_shared_expense_raises_on_non_positive_amount():
    ledger = Ledger()
    with pytest.raises(ValueError):
        ledger.add_shared_expense("alice", "0", ["bob"])
    
    with pytest.raises(ValueError):
        ledger.add_shared_expense("alice", "-10.00", ["bob"])


def test_shared_expense_raises_on_empty_participants():
    ledger = Ledger()
    with pytest.raises(ValueError):
        ledger.add_shared_expense("alice", "100.00", [])


def test_shared_expense_raises_on_duplicate_participants():
    ledger = Ledger()
    with pytest.raises(ValueError):
        ledger.add_shared_expense("alice", "100.00", ["bob", "carol", "bob"])


def test_shared_expense_with_decimal_input():
    ledger = Ledger()
    ledger.add_shared_expense("alice", Decimal("45.67"), ["alice", "bob"])
    balances = ledger.balances()
    # 4567 paise / 2 = 2283 base, 1 leftover
    # alice gets 2284 paise = 22.84, bob gets 2283 = 22.83
    # alice balance: +45.67 (payer) -22.84 (participant) = 22.83
    assert balances["alice"] == Decimal("22.83")
    assert balances["bob"] == Decimal("-22.83")


def test_shared_expense_with_int_input():
    ledger = Ledger()
    ledger.add_shared_expense("alice", 100, ["alice", "bob"])
    balances = ledger.balances()
    assert balances["alice"] == Decimal("50.00")
    assert balances["bob"] == Decimal("-50.00")


def test_shared_expense_with_string_input():
    ledger = Ledger()
    ledger.add_shared_expense("alice", "75.50", ["alice", "bob", "carol"])
    balances = ledger.balances()
    # 7550 paise / 3 = 2516 base, 2 leftover
    # alice gets 2517, bob gets 2517, carol gets 2516
    assert balances["alice"] == Decimal("50.33")  # +75.50 -25.17
    assert balances["bob"] == Decimal("-25.17")
    assert balances["carol"] == Decimal("-25.16")


def test_shared_expense_rejects_float():
    ledger = Ledger()
    with pytest.raises(TypeError):
        ledger.add_shared_expense("alice", 10.5, ["bob"])


def test_shared_expense_complex_leftover():
    ledger = Ledger()
    # 10000 paise split among 7 people = 1428 base, 4 leftover
    # First 4 alphabetically get 1429 paise each
    # Last 3 get 1428 paise each
    participants = ["grace", "frank", "eve", "dave", "carol", "bob", "alice"]
    ledger.add_shared_expense("payer", "100.00", participants)
    balances = ledger.balances()
    
    assert balances["payer"] == Decimal("100.00")
    # Sorted: alice, bob, carol, dave get 14.29 each
    # eve, frank, grace get 14.28 each
    assert balances["alice"] == Decimal("-14.29")
    assert balances["bob"] == Decimal("-14.29")
    assert balances["carol"] == Decimal("-14.29")
    assert balances["dave"] == Decimal("-14.29")
    assert balances["eve"] == Decimal("-14.28")
    assert balances["frank"] == Decimal("-14.28")
    assert balances["grace"] == Decimal("-14.28")
    
    # Verify sum is zero
    total = sum(balances.values(), start=Decimal("0.00"))
    assert total == Decimal("0.00")
