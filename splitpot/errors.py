class SettlementError(ValueError):
    """Raised when balances cannot be settled (for example, they do not sum to zero)."""
