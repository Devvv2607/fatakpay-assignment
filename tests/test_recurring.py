import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from taskflow.cli import main
from taskflow.store import TaskStore

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def path(tmp_path, monkeypatch):
    path = tmp_path / "tasks.json"
    monkeypatch.setenv("TASKFLOW_STORE", str(path))
    return path


def run_module(*args):
    return subprocess.run(
        [sys.executable, "-m", "taskflow", *args],
        cwd=ROOT,
        env=os.environ.copy(),
        capture_output=True,
        text=True,
    )


def test_command_line_round_trip(path):
    added = run_module("add", "Water plants", "--due", "2027-01-10", "--every", "2w", "--tag", "home")
    assert added.returncode == 0, added.stderr
    done = run_module("done", "1")
    assert done.returncode == 0, done.stderr

    listed = run_module("list", "--all")
    assert listed.stdout.splitlines() == [
        "[x]   1  2027-01-10  Water plants #home (every 2w)",
        "[ ]   2  2027-01-24  Water plants #home (every 2w)",
    ]


@pytest.mark.parametrize(
    "due, every, expected",
    [
        (date(2027, 1, 10), "3d", date(2027, 1, 13)),
        (date(2027, 1, 31), "2w", date(2027, 2, 14)),
        (date(2027, 12, 31), "48h", date(2028, 1, 2)),
        (date(2028, 2, 28), "1d", date(2028, 2, 29)),
    ],
)
def test_next_due_date(path, due, every, expected):
    store = TaskStore()
    task = store.add("A", due, every=every)
    store.complete(task.id)
    assert TaskStore().list_tasks()[0].due == expected


def test_series_keeps_repeating_with_copied_tags(path):
    store = TaskStore()
    store.add("A", date(2027, 1, 1), ["x", "y"], every=" 3 D ")
    store.complete(1)
    store.complete(2)

    tasks = TaskStore().tasks
    assert [(t.id, t.done, t.due.day) for t in tasks] == [(1, True, 1), (2, True, 4), (3, False, 7)]
    assert all(t.tags == ["x", "y"] and t.every == "3d" for t in tasks)
    assert store.tasks[0].tags is not store.tasks[1].tags


def test_completing_twice_creates_one_follow_up(path):
    store = TaskStore()
    store.add("A", date(2027, 1, 1), every="1w")
    store.complete(1)
    store.complete(1)
    assert len(TaskStore().tasks) == 2


@pytest.mark.parametrize("every", ["", "3", "3m", "-1d", "0d", "12h", "36h", "999999999w", "9999999d"])
def test_add_rejects_bad_interval(path, capsys, every):
    with pytest.raises(SystemExit) as error:
        main(["add", "A", "--due", "2027-01-01", f"--every={every}"])
    assert error.value.code == 2
    assert "error:" in capsys.readouterr().err
    assert not path.exists()


def test_every_requires_due(path, capsys):
    with pytest.raises(SystemExit) as error:
        main(["add", "A", "--every", "3d"])
    assert error.value.code == 2
    assert "needs a due date" in capsys.readouterr().err
    assert not path.exists()


def test_done_leaves_task_open_when_next_date_is_out_of_range(path, capsys):
    store = TaskStore()
    store.add("A", date(9999, 12, 30), every="1d")
    store.complete(1)

    assert main(["done", "2"]) == 1
    assert "out of range" in capsys.readouterr().err
    assert [t.done for t in TaskStore().tasks] == [True, False]


def test_existing_data_file_keeps_its_format(path, capsys):
    old = {"tasks": [{"id": 1, "title": "Old", "due": "2027-01-01", "done": False, "tags": ["work"]}]}
    path.write_text(json.dumps(old))

    assert main(["list"]) == 0
    assert capsys.readouterr().out == "[ ]   1  2027-01-01  Old #work\n"
    assert main(["done", "1"]) == 0

    old["tasks"][0]["done"] = True
    assert json.loads(path.read_text()) == old


def test_list_puts_undated_tasks_last(path):
    store = TaskStore()
    store.add("Undated")
    store.add("Dated", date(2027, 1, 1))
    assert [t.title for t in store.list_tasks()] == ["Dated", "Undated"]
