from collections import defaultdict
from collections.abc import Sequence
from decimal import Decimal

from splitpot.money import PAISA, to_money


class Ledger:
    """Tracks what each player put in and took out.

    A positive balance means the player is owed money; negative means they owe.
    """

    def __init__(self) -> None:
        self._balances: dict[str, Decimal] = defaultdict(lambda: Decimal("0.00"))

    def add_buyin(self, player: str, amount: Decimal | int | str) -> None:
        amt = to_money(amount)
        if amt <= 0:
            raise ValueError("buy-in must be positive")
        self._balances[player] -= amt

    def add_cashout(self, player: str, amount: Decimal | int | str) -> None:
        amt = to_money(amount)
        if amt < 0:
            raise ValueError("cash-out cannot be negative")
        self._balances[player] += amt

    def add_shared_expense(
        self, payer: str, amount: Decimal | int | str, participants: Sequence[str]
    ) -> None:
        """Record that payer paid amount on behalf of all participants."""
        amt = to_money(amount)
        if amt <= 0:
            raise ValueError("expense must be positive")
        names = sorted(participants)
        if not names or len(set(names)) != len(names):
            raise ValueError("participants must be non-empty with no duplicates")
        share, extra = divmod(int(amt / PAISA), len(names))
        self._balances[payer] += amt
        for index, name in enumerate(names):
            self._balances[name] -= (share + (index < extra)) * PAISA

    def balances(self) -> dict[str, Decimal]:
        return dict(self._balances)
