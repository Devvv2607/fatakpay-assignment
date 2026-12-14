import json
import os
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

from .core.intervals import parse_interval
from .models import Task

DEFAULT_PATH = Path.home() / ".taskflow.json"


class TaskStore:
    """Stores tasks in a JSON file. Set TASKFLOW_STORE to change the file location."""

    def __init__(self, path: Optional[str] = None):
        self.path = Path(path or os.environ.get("TASKFLOW_STORE", DEFAULT_PATH))
        self.tasks: list[Task] = []
        self._load()

    def _load(self) -> None:
        if self.path.exists():
            data = json.loads(self.path.read_text())
            self.tasks = [Task.from_dict(item) for item in data.get("tasks", [])]

    def save(self) -> None:
        payload = {"tasks": [task.to_dict() for task in self.tasks]}
        self.path.write_text(json.dumps(payload, indent=2))

    def next_id(self) -> int:
        return max((task.id for task in self.tasks), default=0) + 1

    def add(self, title: str, due: Optional[date] = None, tags: Optional[list[str]] = None, recur_interval: Optional[str] = None) -> Task:
        task = Task(id=self.next_id(), title=title, due=due, tags=tags or [], recur_interval=recur_interval)
        self.tasks.append(task)
        self.save()
        return task

    def get(self, task_id: int) -> Task:
        for task in self.tasks:
            if task.id == task_id:
                return task
        raise KeyError(f"No task with id {task_id}")

    def complete(self, task_id: int) -> Task:
        task = self.get(task_id)
        task.done = True
        self.save()
        
        # If this is a recurring task, create a new one with the next due date
        if task.recur_interval and task.due:
            interval = parse_interval(task.recur_interval)
            next_due = task.due + interval
            new_task = self.add(task.title, next_due, task.tags, task.recur_interval)
            return task
        
        return task

    def list_tasks(self, include_done: bool = False) -> list[Task]:
        tasks = [task for task in self.tasks if include_done or not task.done]
        return sorted(tasks, key=lambda task: (task.due is None, task.due))

    def overdue(self, today: date, grace: timedelta) -> list[Task]:
        return [
            task
            for task in self.tasks
            if not task.done and task.due is not None and task.due + grace < today
        ]
