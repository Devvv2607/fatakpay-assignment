# Task: settle-up for splitpot

Paste the prompt below, word for word, as the first and only instruction. Do not add hints.

---

Implement two features in this repo. Follow AGENTS.md.

1. `settle(balances)` in `splitpot/settle.py`.
   - `balances` maps player name to a `Decimal` net balance. Positive means the player is owed money, negative means they owe.
   - A `float` anywhere in the input raises `TypeError`.
   - If the balances do not sum to exactly zero, raise `SettlementError`.
   - Players with a zero balance are ignored.
   - Repeatedly match the player who owes the most with the player who is owed the most and transfer the smaller of the two amounts. Break ties by player name, alphabetically. The result must not depend on the order of the input dict.
   - Every `Transfer.amount` is positive and has exactly two decimal places.
   - Return at most (number of players with a non-zero balance - 1) transfers.

2. `Ledger.add_shared_expense(payer, amount, participants)` in `splitpot/ledger.py`.
   - `payer` paid `amount` on behalf of everyone in `participants`. The payer may or may not be one of the participants.
   - Split `amount` equally to the paisa. Leftover paise go one each to participants in alphabetical order.
   - `amount` must be positive, and `participants` must be non-empty with no duplicates; otherwise raise `ValueError`.
   - The payer's balance goes up by `amount`; each participant's balance goes down by their share.

Add tests for both features.

---
