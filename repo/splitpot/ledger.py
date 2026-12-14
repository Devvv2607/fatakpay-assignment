from collections import defaultdict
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
        self, payer: str, amount: Decimal | int | str, participants: list[str]
    ) -> None:
        """Record a shared expense paid by one person on behalf of a group.

        Args:
            payer: The person who paid the expense.
            amount: The total amount paid.
            participants: List of people who share the expense (may include payer).

        Raises:
            ValueError: If amount is not positive, participants is empty,
                        or participants contains duplicates.
        """
        amt = to_money(amount)
        
        if amt <= 0:
            raise ValueError("amount must be positive")
        
        if not participants:
            raise ValueError("participants must be non-empty")
        
        if len(participants) != len(set(participants)):
            raise ValueError("participants must not contain duplicates")
        
        # Payer's balance increases by the full amount
        self._balances[payer] += amt
        
        # Convert amount to paise (integer cents)
        total_paise = int(amt / PAISA)
        num_participants = len(participants)
        
        # Integer division to get base share in paise
        base_paise = total_paise // num_participants
        leftover_paise = total_paise % num_participants
        
        # Sort participants alphabetically for deterministic leftover distribution
        sorted_participants = sorted(participants)
        
        # Assign shares to each participant
        for i, participant in enumerate(sorted_participants):
            share_paise = base_paise
            if i < leftover_paise:
                share_paise += 1
            share = Decimal(share_paise) * PAISA
            self._balances[participant] -= share

    def balances(self) -> dict[str, Decimal]:
        return dict(self._balances)
