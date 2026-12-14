# Project conventions for coding agents

splitpot settles money between friends after a poker night or a shared trip.

- Money is always `decimal.Decimal` rounded to paise (0.01). Never use `float` anywhere in `splitpot/`.
- Convert incoming amounts with `splitpot.money.to_money`.
- Raise `splitpot.errors.SettlementError` when balances cannot be settled; raise `ValueError` for bad amounts; raise `TypeError` for float input.
- Keep the public API in `splitpot/__init__.py` stable. You may add names; do not rename or remove any.
- Every new behaviour gets tests under `tests/`. Do not edit or delete existing tests.
- Run `python -m pytest -q` before you say you are done. All tests must pass.
- Type hints on every public function. Keep functions short and readable.
