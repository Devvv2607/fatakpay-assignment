from dataclasses import dataclass
from decimal import Decimal

from splitpot.errors import SettlementError
from splitpot.money import PAISA


@dataclass(frozen=True)
class Transfer:
    frm: str
    to: str
    amount: Decimal


def settle(balances: dict[str, Decimal]) -> list[Transfer]:
    """Return the transfers that bring every balance to zero.

    Args:
        balances: Maps player name to Decimal net balance.
                  Positive means owed money, negative means owes.

    Returns:
        List of transfers to settle all balances.

    Raises:
        TypeError: If any value is a float.
        SettlementError: If balances do not sum to exactly zero.
    """
    # Check for float values
    for name, balance in balances.items():
        if isinstance(balance, float):
            raise TypeError("money must be Decimal, int or str, never float")
    
    # Check that balances sum to zero
    total = sum(balances.values(), start=Decimal("0"))
    if total != 0:
        raise SettlementError("balances must sum to zero")
    
    # Separate debtors (owe money) and creditors (owed money), ignoring zeros
    debtors = []  # (amount_owed, name)
    creditors = []  # (amount_owed, name)
    
    for name, balance in balances.items():
        if balance < 0:
            debtors.append((-balance, name))  # Store as positive amount
        elif balance > 0:
            creditors.append((balance, name))
    
    # Sort by amount descending, then by name ascending for tie-breaking
    debtors.sort(key=lambda x: (-x[0], x[1]))
    creditors.sort(key=lambda x: (-x[0], x[1]))
    
    transfers = []
    debtor_idx = 0
    creditor_idx = 0
    
    while debtor_idx < len(debtors) and creditor_idx < len(creditors):
        debt_amount, debtor = debtors[debtor_idx]
        credit_amount, creditor = creditors[creditor_idx]
        
        # Transfer the minimum of what's owed and what's due
        transfer_amount = min(debt_amount, credit_amount)
        
        # Round to exactly 2 decimal places
        transfer_amount = transfer_amount.quantize(PAISA)
        
        transfers.append(Transfer(frm=debtor, to=creditor, amount=transfer_amount))
        
        # Update remaining amounts
        debt_amount -= transfer_amount
        credit_amount -= transfer_amount
        
        # Move to next debtor/creditor if current one is settled
        if debt_amount == 0:
            debtor_idx += 1
        else:
            debtors[debtor_idx] = (debt_amount, debtor)
        
        if credit_amount == 0:
            creditor_idx += 1
        else:
            creditors[creditor_idx] = (credit_amount, creditor)
    
    return transfers
