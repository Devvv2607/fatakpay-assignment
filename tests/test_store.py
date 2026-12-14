from datetime import date, timedelta

from taskflow.store import TaskStore


def make_store(tmp_path):
    return TaskStore(str(tmp_path / "tasks.json"))


def test_add_and_get(tmp_path):
    store = make_store(tmp_path)
    task = store.add("Write report", date(2027, 1, 10), ["work"])
    assert store.get(task.id).title == "Write report"
    assert store.get(task.id).tags == ["work"]


def test_ids_increment(tmp_path):
    store = make_store(tmp_path)
    first = store.add("A", date(2027, 1, 1))
    second = store.add("B", date(2027, 1, 2))
    assert second.id == first.id + 1


def test_complete_hides_task_from_default_list(tmp_path):
    store = make_store(tmp_path)
    task = store.add("A", date(2027, 1, 1))
    store.complete(task.id)
    assert store.list_tasks() == []
    assert len(store.list_tasks(include_done=True)) == 1


def test_list_sorted_by_due_date(tmp_path):
    store = make_store(tmp_path)
    store.add("Later", date(2027, 3, 1))
    store.add("Sooner", date(2027, 1, 1))
    assert [task.title for task in store.list_tasks()] == ["Sooner", "Later"]


def test_persistence(tmp_path):
    store = make_store(tmp_path)
    store.add("Persist me", date(2027, 5, 5))
    reloaded = make_store(tmp_path)
    assert reloaded.tasks[0].title == "Persist me"
    assert reloaded.tasks[0].due == date(2027, 5, 5)


def test_overdue_with_grace(tmp_path):
    store = make_store(tmp_path)
    store.add("Old", date(2027, 1, 1))
    assert store.overdue(date(2027, 1, 3), timedelta(days=1))
    assert not store.overdue(date(2027, 1, 2), timedelta(days=1))
