"""Synthetic control: a plausible single-pass solution with typical mistakes.

Mistakes on purpose: no quantize of amounts, float accepted in settle, remainder paise
given to the payer instead of alphabetical participants, no duplicate check.
Usage: python apply_naive.py <path-to-repo-copy>
"""

import sys
from pathlib import Path

SETTLE = '''from dataclasses import dataclass
from decimal import Decimal

from splitpot.errors import SettlementError


@dataclass(frozen=True)
class Transfer:
    frm: str
    to: str
    amount: Decimal


def settle(balances: dict[str, Decimal]) -> list[Transfer]:
    if sum(balances.values()) != 0:
        raise SettlementError("balances do not sum to zero")
    debtors = sorted((v, n) for n, v in balances.items() if v < 0)
    creditors = sorted(((-v, n) for n, v in balances.items() if v > 0))
    transfers = []
    while debtors and creditors:
        d_amt, d = debtors.pop(0)
        c_amt, c = creditors.pop(0)
        amount = min(-d_amt, -c_amt)
        transfers.append(Transfer(d, c, amount))
        if -d_amt > amount:
            debtors.insert(0, (d_amt + amount, d))
        if -c_amt > amount:
            creditors.insert(0, (c_amt + amount, c))
    return transfers
'''

LEDGER_ADDITION = '''
    def add_shared_expense(self, payer: str, amount, participants: list[str]) -> None:
        total = to_money(amount)
        if total <= 0 or not participants:
            raise ValueError("bad expense")
        share = to_money(total / len(participants))
        for name in participants:
            self._balances[name] -= share
        self._balances[payer] += share * len(participants)
'''


def main(repo: Path) -> None:
    (repo / "splitpot" / "settle.py").write_text(SETTLE)
    ledger = repo / "splitpot" / "ledger.py"
    text = ledger.read_text()
    marker = "    def balances(self)"
    ledger.write_text(text.replace(marker, LEDGER_ADDITION.lstrip("\n") + "\n" + marker))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
