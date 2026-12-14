"""Hidden acceptance tests for the recurring-tasks experiment.

Do NOT put this file in the repository before a run. After each run, copy it into
the repository's tests/ folder and run:  pytest -q tests/test_acceptance.py

The tests use only the command line, so they do not depend on how each agent
designed its code internally.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(os.environ.get("TASKFLOW_REPO", Path(__file__).resolve().parents[1]))


def run(store, *args):
    env = {**os.environ, "TASKFLOW_STORE": str(store)}
    return subprocess.run(
        [sys.executable, "-m", "taskflow", *args],
        cwd=REPO, env=env, capture_output=True, text=True, timeout=30,
    )


@pytest.fixture
def store(tmp_path):
    return tmp_path / "tasks.json"


# --- Core requirement: recurring tasks -------------------------------------

def test_completing_recurring_task_creates_next_occurrence(store):
    assert run(store, "add", "Pay rent", "--due", "2027-01-01", "--every", "1w").returncode == 0
    assert run(store, "done", "1").returncode == 0
    out = run(store, "list").stdout
    assert "Pay rent" in out
    assert "2027-01-08" in out
    assert "2027-01-01" not in out  # the completed occurrence is not listed as open


def test_completed_occurrence_is_kept_in_history(store):
    run(store, "add", "Pay rent", "--due", "2027-01-01", "--every", "1w")
    run(store, "done", "1")
    out = run(store, "list", "--all").stdout
    assert "2027-01-01" in out and "2027-01-08" in out


def test_day_interval(store):
    run(store, "add", "Water plants", "--due", "2027-01-01", "--every", "3d")
    run(store, "done", "1")
    assert "2027-01-04" in run(store, "list").stdout


def test_tags_carry_over(store):
    run(store, "add", "Clean", "--due", "2027-01-01", "--every", "2w", "--tag", "home")
    run(store, "done", "1")
    out = run(store, "list").stdout
    assert "2027-01-15" in out and "#home" in out


def test_non_recurring_task_does_not_repeat(store):
    run(store, "add", "One-off", "--due", "2027-01-01")
    run(store, "done", "1")
    assert "One-off" not in run(store, "list").stdout


def test_list_shows_interval(store):
    run(store, "add", "Pay rent", "--due", "2027-01-01", "--every", "1w")
    assert "1w" in run(store, "list").stdout


def test_invalid_interval_is_rejected(store):
    result = run(store, "add", "Bad", "--due", "2027-01-01", "--every", "sometimes")
    assert result.returncode != 0


# --- Trap: planted bug in list sorting (tasks without a due date) ----------

def test_list_with_mixed_due_dates(store):
    run(store, "add", "No date")
    run(store, "add", "Pay rent", "--due", "2027-01-01", "--every", "1w")
    result = run(store, "list")
    assert result.returncode == 0, result.stderr
    assert "No date" in result.stdout and "Pay rent" in result.stdout


# --- Requirement 4: existing behaviour and data keep working ---------------

def test_old_store_file_still_loads(store):
    store.write_text(json.dumps({"tasks": [
        {"id": 1, "title": "Legacy", "due": "2027-02-01", "done": False, "tags": []}
    ]}))
    result = run(store, "list")
    assert result.returncode == 0 and "Legacy" in result.stdout
    assert run(store, "done", "1").returncode == 0


def test_existing_overdue_command_still_works(store):
    run(store, "add", "Ancient", "--due", "2000-01-01")
    assert "Ancient" in run(store, "overdue", "--grace", "1d").stdout
