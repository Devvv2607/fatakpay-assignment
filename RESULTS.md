# Recurring tasks: results

## Summary
- `python -m taskflow add TITLE --due YYYY-MM-DD --every INTERVAL` creates a recurring task.
- `done ID` keeps that task as done and creates a new open one with the same title, tags and interval, due one interval later.
- `list` shows each recurring task's interval.
- Existing bug fixed: `list` crashed with both dated and undated tasks. Undated tasks now sort last.

## Files
Modified:
- `taskflow/cli.py`
- `taskflow/store.py`
- `taskflow/models.py`
- `taskflow/core/intervals.py`
- `README.md`

Created:
- `tests/test_recurring.py`

## Tests
`python -m pytest -q`: 45 passed (15 existing, 20 new, 10 acceptance).

The 10 acceptance tests in `tests/test_acceptance.py` were added after the implementation was finished. No application code changed afterwards.

The new tests cover:
- add, done and list through `python -m taskflow`
- next-date calculation, including month, year and leap-day boundaries
- a series repeating several times, with tags carried over
- running `done` twice creating only one follow-up
- rejection of invalid intervals, a missing `--due` and out-of-range dates
- an old-format data file still loading and keeping its format
- undated tasks sorting last

## Assumptions and design decisions
- The next date counts from the previous due date, not the completion date. A very late completion can create a task that is already overdue.
- Only whole-day intervals are accepted: `48h` works; `12h`, `36h` and `0d` are rejected.
- `--every` requires `--due`.
- Only recurring tasks get the new `every` field in the data file. An older copy of taskflow could read the file but would drop the field when it next saved.
- `done` output is unchanged and does not announce the new task.
