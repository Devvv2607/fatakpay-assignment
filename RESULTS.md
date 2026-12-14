# Experiment 2: splitpot settlement (Claude Code)

Model: Claude Sonnet 5.5. One run.

## What was built

- `settle(balances)` in `splitpot/settle.py`
- `Ledger.add_shared_expense(payer, amount, participants)` in `splitpot/ledger.py`
- Tests in `tests/test_settle.py` and `tests/test_shared_expense.py`

One choice the task did not specify: `settle` raises `ValueError` for balances with
fractions of a paisa that sum to zero.

## Results

| Metric | Claude Code |
|--------|-------------|
| Hidden checks (/18) | 18/18 |
| Hidden cases (/218) | 218/218 |
| Own tests passing | 21/21 |
| Tests added | 18 |
| Float uses | 0 |
| Lint issues | 0 |
| Files changed | 4 |
| Python lines added | 154 |
| Original tests edited | No |
| Time (min) | ~0.7 |
| Cost | Not recorded |
| Interventions | 0 |
| Test runs by agent | 1 |
| Files read before first edit | 8 |
| Fix cycles | 0 |

Hidden tests and code metrics were measured with the benchmark script after the code
was finished. Time is from the session timestamps, prompt to final reply.

## Run the tests

```bash
python -m pytest -q
```
