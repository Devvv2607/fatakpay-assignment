# AI Code Generation Experiments: Kiro vs Claude Code

This repository records experiments comparing **Kiro AI** (an agentic AI software engineer) and **Claude Code** (Anthropic's agentic coding tool) on the same coding tasks.

## Experiment 1: Recurring Tasks

### Summary

**Question:** given the same small codebase and the same written task, how well does each tool add a feature on its own?

**Setup:** the starting point was `taskflow`, a small Python command-line task manager that uses only the standard library. Both tools received the same requirements: let a task repeat at a fixed interval, create the next occurrence when it is marked done, show the interval in the task list, keep existing commands and data files working, and add tests. Each implementation lives on its own branch.

**How it was checked:** each tool wrote its own tests. Afterwards, the same 10 command-line acceptance tests, not available during the initial implementation, were run against both. One of them targets a bug planted in the starting code: `list` crashes when tasks with and without due dates are mixed.

**What happened:**

| | Kiro AI | Claude Code |
|---|---------|-------------|
| Recurring tasks feature | Implemented | Implemented |
| Planted `list` bug | Fixed in a follow-up commit, together with adding the acceptance tests | Fixed during the initial implementation |
| Own test suite, including existing tests | 25 passed | 35 passed |
| Acceptance tests | 10/10 (after the follow-up fix) | 10/10 (no code changes) |

**How to read this:** it is one run of each tool on one small task, so it does not show which tool is better in general. Code quality has not been independently reviewed, and the Claude Code figures were compiled by Claude Code itself.

### Experiment Design

**Task:** Add support for recurring tasks to a command-line task manager application

**Requirements:**
1. Add `--every INTERVAL` flag to create recurring tasks (format: 3d, 2w, etc.)
2. When marking a recurring task as done, create a new instance with the next due date
3. Display recurrence interval in task listings
4. Maintain backwards compatibility with existing data
5. Add comprehensive test coverage

**Programming Constraints:**
- Python standard library only (no external dependencies for app code)
- Maintain existing CLI interface
- Keep data file format compatible
- All tests must pass with `python -m pytest -q`

### Results Comparison

#### Implementation Quality

| Aspect | Kiro AI | Claude Code |
|--------|---------|-----------|
| **Completeness** | ✅ Full implementation | ✅ Full implementation |
| **Code Quality** | Clean, idiomatic Python | Not independently reviewed |
| **Test Coverage** | 25 tests (10 new + 15 existing) | 35 tests (20 new + 15 existing) |
| **Backwards Compatibility** | ✅ Fully maintained | ✅ Fully maintained |
| **Documentation** | Comprehensive summary provided | Summary (`RESULTS.md`) and README usage section |

#### Development Metrics

| Metric | Kiro AI | Claude Code |
|--------|---------|-----------|
| **Files Modified** | 3 files | 5 files (incl. README) |
| **Files Created** | 2 test files | 1 test file |
| **Lines of Code** | ~350 lines (including tests) | ~200 lines added (including tests and docs) |
| **Test Pass Rate** | 100% (25/25 tests) | 100% (35/35 tests) |
| **Execution Time** | ~2.90 seconds (full test suite) | ~2.1 seconds (35 tests) |
| **Development Time** | Single autonomous session | Single autonomous session |

#### Feature Implementation Details

| Feature | Kiro AI | Claude Code |
|---------|---------|-----------|
| **CLI Flag (`--every`)** | ✅ Implemented with validation | ✅ Implemented with validation |
| **Task Model Extension** | ✅ Added `recur_interval` field | ✅ Added `every` field (saved only for recurring tasks) |
| **Auto-Creation Logic** | ✅ Creates new task on completion | ✅ Creates new task on completion, once per task |
| **Date Calculation** | ✅ Uses existing interval parser | ✅ Uses existing interval parser, whole days only |
| **Display Format** | ✅ Shows "every Xd/Xw" in list | ✅ Shows "(every Xd/Xw)" in list |
| **Error Handling** | ✅ Validates interval format | ✅ Rejects bad, zero, sub-day and out-of-range intervals, and a missing `--due` |
| **Edge Cases** | ✅ Handles tasks without due dates | ✅ Handles tasks without due dates and repeated `done` |

#### Test Coverage

| Test Category | Kiro AI | Claude Code |
|---------------|---------|-----------|
| **Unit Tests** | 8 recurring task tests | 7 store-level test cases |
| **Integration Tests** | 2 CLI workflow tests | 13 command-line test cases |
| **Edge Case Coverage** | ✅ Comprehensive | ✅ Month, year and leap-day boundaries, bad input |
| **Legacy Compatibility** | ✅ Verified with old data format | ✅ Verified with old data format |

#### Kiro AI - Detailed Results

**Modified Files:**
- `taskflow/models.py` - Added `recur_interval` optional field
- `taskflow/store.py` - Enhanced `add()` and `complete()` methods
- `taskflow/cli.py` - Added `--every` argument and interval display

**Created Test Files:**
- `tests/test_recurring.py` - 8 unit tests for core recurring functionality
- `tests/test_cli_recurring.py` - 2 integration tests for CLI workflow

**Test Results:**
```
25 passed in 2.90s
```

**Key Design Decisions:**
1. Stored interval as string (e.g., "3d") to preserve user input format
2. Original task stays in history when completed; new task gets new ID
3. Recurring tasks without due dates don't generate new instances
4. Validation happens at CLI input time using existing parser
5. Backwards compatible - `recur_interval` defaults to `None`

#### Claude Code - Detailed Results

**Modified Files:**
- `taskflow/models.py` - Added `every` optional field
- `taskflow/store.py` - Enhanced `add()` and `complete()` methods; fixed list sorting with undated tasks
- `taskflow/cli.py` - Added `--every` argument and interval display
- `taskflow/core/intervals.py` - Added validation for repeat intervals
- `README.md` - Documented recurring tasks

**Created Test Files:**
- `tests/test_recurring.py` - 20 test cases for recurring behaviour and compatibility

**Test Results:**
```
35 passed
45 passed (with the 10 acceptance tests)
```

**Key Design Decisions:**
1. The next due date counts from the previous due date, not the completion date
2. Only whole-day intervals are accepted (`48h` works; `12h` and `0d` are rejected)
3. `--every` requires `--due`
4. Non-recurring tasks are saved in the original data format
5. Completing an already completed task does not create another copy

#### Acceptance Tests

The same 10 command-line tests (`tests/test_acceptance.py`), not available during the initial implementation:

| Kiro AI | Claude Code |
|---------|-------------|
| 10/10 as reported in commit `453d083`, which also fixed list sorting with undated tasks | 10/10 with no code changes after the tests were added |

### Branch Structure

- **`main`** - This comparison document only
- **`kiro-recurring-tasks-implementation`** - Complete Kiro implementation with all code and tests
- **`claude-code-experiment-results`** - Complete Claude Code implementation with all code, tests and results

### Evaluation Criteria

The comparison evaluates both implementations on:

1. **Functional Correctness** - Does it meet all requirements?
2. **Code Quality** - Is the code clean, maintainable, and idiomatic?
3. **Test Coverage** - Are edge cases handled? Do tests pass?
4. **Backwards Compatibility** - Do existing features still work?
5. **Documentation** - Is the implementation well-documented?
6. **Development Process** - How autonomous was the implementation?
7. **Error Handling** - Are invalid inputs properly handled?
8. **Performance** - How fast do tests execute?

### Viewing the Code

To see the Kiro implementation:

```bash
git checkout kiro-recurring-tasks-implementation
```

To see the Claude Code implementation:

```bash
git checkout claude-code-experiment-results
```

To run the tests:

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

To test the CLI:

```bash
# Add a recurring task
python -m taskflow add "Daily standup" --due 2027-01-10 --every 1d --tag work

# List tasks (shows interval)
python -m taskflow list

# Complete a recurring task (creates next instance)
python -m taskflow done 1

# View all tasks including completed ones
python -m taskflow list --all
```

### Experiment Methodology

1. **Same Task Specification** - Both AIs received identical requirements
2. **Same Codebase** - Started from the same base task manager implementation
3. **Same Constraints** - Python stdlib only, backwards compatibility required
4. **Same Success Criteria** - All tests must pass, all features must work
5. **Autonomous Execution** - Minimal human intervention in the implementation process

### Conclusions

> **Overall verdict: to be decided by the reviewer.** Both implementations now report all 10 acceptance tests passing. Code quality has not been independently compared.

The goal of this experiment is to objectively compare autonomous code generation capabilities, design decision-making, test coverage, and overall software engineering quality between different AI systems.

---

**Experiment Date:** December 2026  
**Repository:** https://github.com/Devvv2607/fatakpay-assignment.git  
**Task:** Recurring Tasks Feature Implementation  
**Programming Language:** Python 3.13+

---

## Experiment 2: Splitpot Settlement

### Summary

**Question:** given the same repository, project conventions (`AGENTS.md`) and task, how well does each tool implement money-handling code with strict rules?

**Task:** in `splitpot`, a small Python library that settles money between friends, implement `settle(balances)` (turn net balances into a short list of transfers) and `Ledger.add_shared_expense(...)` (split a cost to the paisa), using `Decimal` only, and add tests.

**How it was checked:** 18 hidden acceptance checks (218 cases), plus lint, float-use and footprint checks.

**What happened:** both tools passed all 18 checks and all 218 cases, with no lint issues, no float uses and no edits to the original tests. Kiro added more tests (25 against 18). Claude Code reported fewer test runs and a shorter time.

### Results

| Metric | Kiro | Claude Code |
|--------|------|-------------|
| Model | Claude Sonnet 4.5 | Claude Sonnet 5.5 |
| Hidden checks (/18) | 18/18 | 18/18 |
| Hidden cases (/218) | 218/218 | 218/218 |
| Own tests passing | 28/28 | 21/21 |
| Tests added | 25 | 18 |
| Float uses | 0 | 0 |
| Lint issues | 0 | 0 |
| Files changed | 4 | 4 |
| Python lines added | 141 | 154 |
| Original tests edited | No | No |
| Time (min) | ~8 | ~0.7 |
| Cost | ~15 Kiro credits | Not recorded |
| Interventions | 0 | 0 |
| Test runs by agent | 5 | 1 |
| Files read before first edit | 6 | 8 |
| Fix cycles | 1 | 0 |

**How to read this:**

- **The models differ** (Sonnet 4.5 and Sonnet 5.5), so differences cannot be attributed to the tool alone.
- It is one run of each tool on one small task.
- The Kiro figures are as supplied by the repository owner and were not re-checked. The Claude Code figures were compiled by Claude Code itself.
- The Claude Code run was not fully isolated: it worked in a folder next to the hidden tests and reference solutions (it saw their file names but did not open them before finishing), and its usual connectors and skills were enabled. The isolation of the Kiro run was not checked.
- Code quality has not been independently reviewed.

The Claude Code implementation and its results are on the [`experiment-2-claude-code-results`](https://github.com/Devvv2607/fatakpay-assignment/tree/experiment-2-claude-code-results) branch.
