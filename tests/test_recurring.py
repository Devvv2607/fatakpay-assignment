from datetime import date

from taskflow.store import TaskStore


def make_store(tmp_path):
    return TaskStore(str(tmp_path / "tasks.json"))


def test_add_recurring_task(tmp_path):
    store = make_store(tmp_path)
    task = store.add("Daily standup", date(2027, 1, 10), ["work"], recur_interval="1d")
    assert task.recur_interval == "1d"
    assert task.due == date(2027, 1, 10)


def test_complete_recurring_task_creates_new_task(tmp_path):
    store = make_store(tmp_path)
    task = store.add("Weekly report", date(2027, 1, 10), ["work"], recur_interval="1w")
    task_id = task.id
    
    # Complete the task
    store.complete(task_id)
    
    # Original task should be marked done
    original = store.get(task_id)
    assert original.done is True
    assert original.due == date(2027, 1, 10)
    
    # New task should be created with next due date
    all_tasks = store.list_tasks(include_done=True)
    assert len(all_tasks) == 2
    
    new_task = [t for t in all_tasks if not t.done][0]
    assert new_task.title == "Weekly report"
    assert new_task.due == date(2027, 1, 17)  # 1 week later
    assert new_task.recur_interval == "1w"
    assert new_task.tags == ["work"]
    assert new_task.id != task_id


def test_complete_recurring_task_with_days(tmp_path):
    store = make_store(tmp_path)
    task = store.add("Daily task", date(2027, 1, 10), recur_interval="3d")
    
    store.complete(task.id)
    
    new_task = [t for t in store.list_tasks() if not t.done][0]
    assert new_task.due == date(2027, 1, 13)  # 3 days later


def test_complete_recurring_task_with_weeks(tmp_path):
    store = make_store(tmp_path)
    task = store.add("Biweekly meeting", date(2027, 1, 10), recur_interval="2w")
    
    store.complete(task.id)
    
    new_task = [t for t in store.list_tasks() if not t.done][0]
    assert new_task.due == date(2027, 1, 24)  # 2 weeks later


def test_complete_non_recurring_task_no_new_task(tmp_path):
    store = make_store(tmp_path)
    task = store.add("One-time task", date(2027, 1, 10))
    
    store.complete(task.id)
    
    # Only the completed task should exist
    all_tasks = store.list_tasks(include_done=True)
    assert len(all_tasks) == 1
    assert all_tasks[0].done is True


def test_recurring_task_persistence(tmp_path):
    store = make_store(tmp_path)
    store.add("Recurring", date(2027, 1, 10), ["tag1"], recur_interval="5d")
    
    # Reload from disk
    reloaded = make_store(tmp_path)
    task = reloaded.tasks[0]
    assert task.recur_interval == "5d"
    assert task.tags == ["tag1"]


def test_recurring_task_without_due_date(tmp_path):
    store = make_store(tmp_path)
    task = store.add("No due date", recur_interval="1d")
    
    # Complete should work but not create new task (no due date to calculate from)
    store.complete(task.id)
    
    all_tasks = store.list_tasks(include_done=True)
    assert len(all_tasks) == 1
    assert all_tasks[0].done is True


def test_recurring_task_preserves_all_fields(tmp_path):
    store = make_store(tmp_path)
    task = store.add("Complex task", date(2027, 1, 10), ["tag1", "tag2"], recur_interval="1w")
    
    store.complete(task.id)
    
    new_task = [t for t in store.list_tasks() if not t.done][0]
    assert new_task.title == "Complex task"
    assert new_task.tags == ["tag1", "tag2"]
    assert new_task.recur_interval == "1w"
    assert new_task.due == date(2027, 1, 17)
