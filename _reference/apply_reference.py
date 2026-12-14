"""Writes a reference solution into a copy of the repo. Used only to validate the hidden tests.

Usage: python apply_reference.py <path-to-repo-copy>
"""

import sys
from pathlib import Path

SETTLE = '''from dataclasses import dataclass
from decimal import Decimal

from splitpot.errors import SettlementError
from splitpot.money import PAISA


@dataclass(frozen=True)
class Transfer:
    frm: str
    to: str
    amount: Decimal


def _validate(balances: dict[str, Decimal]) -> dict[str, Decimal]:
    clean: dict[str, Decimal] = {}
    for name, value in balances.items():
        if isinstance(value, float) or not isinstance(value, Decimal):
            raise TypeError(f"balance for {name!r} must be Decimal")
        if value != 0:
            clean[name] = value
    if sum(clean.values(), Decimal(0)) != 0:
        raise SettlementError("balances do not sum to zero")
    return clean


def settle(balances: dict[str, Decimal]) -> list[Transfer]:
    """Greedy settle-up: largest debtor pays largest creditor, ties by name."""
    remaining = _validate(balances)
    transfers: list[Transfer] = []
    while remaining:
        debtor = min(remaining, key=lambda n: (remaining[n], n))
        creditor = min(remaining, key=lambda n: (-remaining[n], n))
        amount = min(-remaining[debtor], remaining[creditor])
        transfers.append(Transfer(debtor, creditor, amount.quantize(PAISA)))
        for name, delta in ((debtor, amount), (creditor, -amount)):
            remaining[name] += delta
            if remaining[name] == 0:
                del remaining[name]
    return transfers
'''

LEDGER_ADDITION = '''
    def add_shared_expense(
        self, payer: str, amount: Decimal | int | str, participants: list[str]
    ) -> None:
        total = to_money(amount)
        if total <= 0:
            raise ValueError("expense must be positive")
        if not participants or len(set(participants)) != len(participants):
            raise ValueError("participants must be non-empty and unique")
        paise = int(total * 100)
        base, extra = divmod(paise, len(participants))
        self._balances[payer] += total
        for i, name in enumerate(sorted(participants)):
            share = Decimal(base + (1 if i < extra else 0)) / 100
            self._balances[name] -= to_money(share)
'''


def main(repo: Path) -> None:
    (repo / "splitpot" / "settle.py").write_text(SETTLE)
    ledger = repo / "splitpot" / "ledger.py"
    text = ledger.read_text()
    marker = "    def balances(self)"
    ledger.write_text(text.replace(marker, LEDGER_ADDITION.lstrip("\n") + "\n" + marker))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
