"""Integration tests for recurring tasks via CLI."""

import os
import subprocess
import tempfile
from pathlib import Path


def test_cli_recurring_task_workflow():
    """Test the full workflow of creating and completing recurring tasks via CLI."""
    with tempfile.TemporaryDirectory() as tmpdir:
        store_path = Path(tmpdir) / "tasks.json"
        env = os.environ.copy()
        env["TASKFLOW_STORE"] = str(store_path)
        
        # Add a recurring task
        result = subprocess.run(
            ["python", "-m", "taskflow", "add", "Daily task", "--due", "2027-01-10", "--every", "1d"],
            capture_output=True,
            text=True,
            env=env
        )
        assert result.returncode == 0
        assert "Added task 1" in result.stdout
        
        # List tasks - should show interval
        result = subprocess.run(
            ["python", "-m", "taskflow", "list"],
            capture_output=True,
            text=True,
            env=env
        )
        assert result.returncode == 0
        assert "every 1d" in result.stdout
        assert "2027-01-10" in result.stdout
        
        # Complete the task
        result = subprocess.run(
            ["python", "-m", "taskflow", "done", "1"],
            capture_output=True,
            text=True,
            env=env
        )
        assert result.returncode == 0
        
        # List should show new task with updated due date
        result = subprocess.run(
            ["python", "-m", "taskflow", "list"],
            capture_output=True,
            text=True,
            env=env
        )
        assert result.returncode == 0
        assert "2027-01-11" in result.stdout  # Next day
        assert "every 1d" in result.stdout
        
        # List all should show both completed and new task
        result = subprocess.run(
            ["python", "-m", "taskflow", "list", "--all"],
            capture_output=True,
            text=True,
            env=env
        )
        assert result.returncode == 0
        assert "[x]" in result.stdout  # Completed task
        assert "2027-01-10" in result.stdout  # Original date
        assert "2027-01-11" in result.stdout  # New date


def test_cli_invalid_interval():
    """Test that invalid intervals are rejected."""
    with tempfile.TemporaryDirectory() as tmpdir:
        store_path = Path(tmpdir) / "tasks.json"
        env = os.environ.copy()
        env["TASKFLOW_STORE"] = str(store_path)
        
        result = subprocess.run(
            ["python", "-m", "taskflow", "add", "Task", "--due", "2027-01-10", "--every", "invalid"],
            capture_output=True,
            text=True,
            env=env
        )
        assert result.returncode == 1
        assert "Invalid interval" in result.stderr
