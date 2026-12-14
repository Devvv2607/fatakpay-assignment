from dataclasses import dataclass
from decimal import Decimal

from splitpot.errors import SettlementError
from splitpot.money import to_money


@dataclass(frozen=True)
class Transfer:
    frm: str
    to: str
    amount: Decimal


def settle(balances: dict[str, Decimal]) -> list[Transfer]:
    """Return the transfers that bring every balance to zero."""
    money = _validate(balances)
    debts = {name: -value for name, value in money.items() if value < 0}
    credits = {name: value for name, value in money.items() if value > 0}
    transfers = []
    while debts:
        frm, to = _largest(debts), _largest(credits)
        amount = min(debts[frm], credits[to])
        transfers.append(Transfer(frm, to, amount))
        _reduce(debts, frm, amount)
        _reduce(credits, to, amount)
    return transfers


def _validate(balances: dict[str, Decimal]) -> dict[str, Decimal]:
    """Return the balances in paise form, rejecting any that cannot be settled exactly."""
    money = {name: to_money(value) for name, value in balances.items()}
    if sum(balances.values()) != 0:
        raise SettlementError("balances must sum to zero")
    if money != balances:
        raise ValueError("balances must be whole paise")
    return money


def _largest(amounts: dict[str, Decimal]) -> str:
    """Name with the biggest amount; ties go to the alphabetically first name."""
    return min(amounts, key=lambda name: (-amounts[name], name))


def _reduce(amounts: dict[str, Decimal], name: str, paid: Decimal) -> None:
    amounts[name] -= paid
    if not amounts[name]:
        del amounts[name]
