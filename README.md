# AI Code Generation Experiment: Kiro vs Claude

## Experiment Overview

This repository contains an experiment comparing code generation capabilities between **Kiro AI** (an agentic AI software engineer) and **Claude AI** (conversational AI assistant) for implementing a recurring tasks feature in a Python CLI task manager.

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

## Results Comparison

### Implementation Quality

| Aspect | Kiro AI | Claude AI |
|--------|---------|-----------|
| **Completeness** | ✅ Full implementation | 🔍 *To be evaluated* |
| **Code Quality** | Clean, idiomatic Python | 🔍 *To be evaluated* |
| **Test Coverage** | 25 tests (10 new + 15 existing) | 🔍 *To be evaluated* |
| **Backwards Compatibility** | ✅ Fully maintained | 🔍 *To be evaluated* |
| **Documentation** | Comprehensive summary provided | 🔍 *To be evaluated* |

### Development Metrics

| Metric | Kiro AI | Claude AI |
|--------|---------|-----------|
| **Files Modified** | 3 files | 🔍 *To be evaluated* |
| **Files Created** | 2 test files | 🔍 *To be evaluated* |
| **Lines of Code** | ~350 lines (including tests) | 🔍 *To be evaluated* |
| **Test Pass Rate** | 100% (25/25 tests) | 🔍 *To be evaluated* |
| **Execution Time** | ~2.90 seconds (full test suite) | 🔍 *To be evaluated* |
| **Development Time** | Single autonomous session | 🔍 *To be evaluated* |

### Feature Implementation Details

| Feature | Kiro AI | Claude AI |
|---------|---------|-----------|
| **CLI Flag (`--every`)** | ✅ Implemented with validation | 🔍 *To be evaluated* |
| **Task Model Extension** | ✅ Added `recur_interval` field | 🔍 *To be evaluated* |
| **Auto-Creation Logic** | ✅ Creates new task on completion | 🔍 *To be evaluated* |
| **Date Calculation** | ✅ Uses existing interval parser | 🔍 *To be evaluated* |
| **Display Format** | ✅ Shows "every Xd/Xw" in list | 🔍 *To be evaluated* |
| **Error Handling** | ✅ Validates interval format | 🔍 *To be evaluated* |
| **Edge Cases** | ✅ Handles tasks without due dates | 🔍 *To be evaluated* |

### Test Coverage

| Test Category | Kiro AI | Claude AI |
|---------------|---------|-----------|
| **Unit Tests** | 8 recurring task tests | 🔍 *To be evaluated* |
| **Integration Tests** | 2 CLI workflow tests | 🔍 *To be evaluated* |
| **Edge Case Coverage** | ✅ Comprehensive | 🔍 *To be evaluated* |
| **Legacy Compatibility** | ✅ Verified with old data format | 🔍 *To be evaluated* |

### Kiro AI - Detailed Results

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

### Claude AI - Results

> **Note:** The Claude AI implementation will be evaluated separately and results will be added here for comparison.

## Branch Structure

- **`main`** - This comparison document only
- **`kiro-recurring-tasks-implementation`** - Complete Kiro implementation with all code and tests

## Evaluation Criteria

The comparison evaluates both implementations on:

1. **Functional Correctness** - Does it meet all requirements?
2. **Code Quality** - Is the code clean, maintainable, and idiomatic?
3. **Test Coverage** - Are edge cases handled? Do tests pass?
4. **Backwards Compatibility** - Do existing features still work?
5. **Documentation** - Is the implementation well-documented?
6. **Development Process** - How autonomous was the implementation?
7. **Error Handling** - Are invalid inputs properly handled?
8. **Performance** - How fast do tests execute?

## Viewing the Code

To see the Kiro implementation:

```bash
git checkout kiro-recurring-tasks-implementation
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

## Experiment Methodology

1. **Same Task Specification** - Both AIs received identical requirements
2. **Same Codebase** - Started from the same base task manager implementation
3. **Same Constraints** - Python stdlib only, backwards compatibility required
4. **Same Success Criteria** - All tests must pass, all features must work
5. **Autonomous Execution** - Minimal human intervention in the implementation process

## Conclusions

> **To be completed after Claude implementation is evaluated**

The goal of this experiment is to objectively compare autonomous code generation capabilities, design decision-making, test coverage, and overall software engineering quality between different AI systems.

---

**Experiment Date:** December 2026  
**Repository:** https://github.com/Devvv2607/fatakpay-assignment.git  
**Task:** Recurring Tasks Feature Implementation  
**Programming Language:** Python 3.13+
