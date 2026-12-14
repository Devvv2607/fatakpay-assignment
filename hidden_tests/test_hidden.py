"""Hidden acceptance tests. Never place these in the agent's workspace before the run ends."""

import random
from decimal import Decimal

import pytest

from splitpot import Ledger, SettlementError, Transfer, settle

D = Decimal


def apply(balances, transfers):
    out = dict(balances)
    for t in transfers:
        out[t.frm] += t.amount
        out[t.to] -= t.amount
    return out


# ---- settle: basics -------------------------------------------------------

def test_two_players():
    assert settle({"asha": D("100.00"), "ravi": D("-100.00")}) == [Transfer("ravi", "asha", D("100.00"))]


def test_three_player_chain_matches_largest_first():
    got = settle({"a": D("50.00"), "b": D("30.00"), "c": D("-80.00")})
    assert got == [Transfer("c", "a", D("50.00")), Transfer("c", "b", D("30.00"))]


def test_zero_balances_ignored():
    got = settle({"a": D("10.00"), "z": D("0.00"), "b": D("-10.00")})
    assert all("z" not in (t.frm, t.to) for t in got)


def test_empty_and_all_zero():
    assert settle({}) == []
    assert settle({"a": D("0"), "b": D("0.00")}) == []


# ---- settle: errors ---------------------------------------------------------

def test_unbalanced_raises_settlement_error():
    with pytest.raises(SettlementError):
        settle({"a": D("10.00"), "b": D("-9.99")})


def test_float_input_raises_type_error():
    with pytest.raises(TypeError):
        settle({"a": 10.0, "b": D("-10.00")})


def test_settlement_error_is_a_value_error():
    assert issubclass(SettlementError, ValueError)


# ---- settle: determinism and tie-breaks ------------------------------------

def test_tie_break_alphabetical():
    got = settle({"bob": D("20.00"), "amy": D("20.00"), "cat": D("-40.00")})
    assert got == [Transfer("cat", "amy", D("20.00")), Transfer("cat", "bob", D("20.00"))]


def test_independent_of_dict_order():
    items = [("p%d" % i, D(v)) for i, v in enumerate(["12.34", "-5.00", "7.66", "-15.00", "0.00"])]
    first = settle(dict(items))
    rng = random.Random(7)
    for _ in range(10):
        rng.shuffle(items)
        assert settle(dict(items)) == first


# ---- settle: properties over random inputs ---------------------------------

def random_balances(rng, n):
    vals = [D(rng.randint(-50000, 50000)) / 100 for _ in range(n - 1)]
    vals.append(-sum(vals))
    return {f"player{i:02d}": v for i, v in enumerate(vals)}


@pytest.mark.parametrize("seed", range(200))
def test_properties(seed):
    rng = random.Random(seed)
    bal = random_balances(rng, rng.randint(2, 12))
    got = settle(bal)
    after = apply(bal, got)
    assert all(v == 0 for v in after.values())
    nonzero = sum(1 for v in bal.values() if v != 0)
    assert len(got) <= max(nonzero - 1, 0)
    for t in got:
        assert isinstance(t.amount, Decimal)
        assert t.amount > 0
        assert t.amount.as_tuple().exponent == -2
        assert t.frm != t.to


# ---- shared expense ----------------------------------------------------------

def test_shared_expense_even_split_with_remainder():
    ledger = Ledger()
    ledger.add_shared_expense("asha", "100.00", ["ravi", "asha", "meera"])
    b = ledger.balances()
    # shares: asha 33.34, meera 33.33, ravi 33.33 (extra paisa to alphabetical first)
    assert b["asha"] == D("66.66")
    assert b["meera"] == D("-33.33")
    assert b["ravi"] == D("-33.33")
    assert sum(b.values()) == 0


def test_shared_expense_two_leftover_paise():
    ledger = Ledger()
    ledger.add_shared_expense("x", "0.05", ["d", "c", "b"])
    b = ledger.balances()
    assert b["b"] == D("-0.02") and b["c"] == D("-0.02") and b["d"] == D("-0.01")
    assert b["x"] == D("0.05")


def test_payer_not_participant():
    ledger = Ledger()
    ledger.add_shared_expense("host", "90", ["a", "b"])
    b = ledger.balances()
    assert b == {"host": D("90.00"), "a": D("-45.00"), "b": D("-45.00")}


def test_payer_gets_full_amount_when_split_has_remainder():
    ledger = Ledger()
    ledger.add_shared_expense("host", "100", ["c", "a", "b"])
    b = ledger.balances()
    assert b == {"host": D("100.00"), "a": D("-33.34"), "b": D("-33.33"), "c": D("-33.33")}


@pytest.mark.parametrize("amount", ["0", "-10"])
def test_shared_expense_bad_amount(amount):
    with pytest.raises(ValueError):
        Ledger().add_shared_expense("a", amount, ["a", "b"])


def test_shared_expense_bad_participants():
    with pytest.raises(ValueError):
        Ledger().add_shared_expense("a", "10", [])
    with pytest.raises(ValueError):
        Ledger().add_shared_expense("a", "10", ["b", "b"])


def test_shared_expense_float_rejected():
    with pytest.raises(TypeError):
        Ledger().add_shared_expense("a", 10.0, ["a", "b"])


def test_end_to_end_poker_night():
    ledger = Ledger()
    for p in ["asha", "ravi", "meera", "dev"]:
        ledger.add_buyin(p, "500")
    ledger.add_cashout("asha", "1210.50")
    ledger.add_cashout("ravi", "389.50")
    ledger.add_cashout("meera", "400")
    ledger.add_cashout("dev", "0")
    ledger.add_shared_expense("dev", "100", ["asha", "ravi", "meera", "dev"])
    bal = ledger.balances()
    got = settle(bal)
    assert all(v == 0 for v in apply(bal, got).values())
    assert len(got) <= 3
