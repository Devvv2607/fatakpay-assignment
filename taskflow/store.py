import json
import os
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

from .core.intervals import parse_recurrence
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

    def add(
        self,
        title: str,
        due: Optional[date] = None,
        tags: Optional[list[str]] = None,
        every: Optional[str] = None,
    ) -> Task:
        if every is not None:
            if due is None:
                raise ValueError("A recurring task needs a due date")
            parse_recurrence(every)
            every = "".join(every.split()).lower()
            self._next_due(due, every)  # reject intervals that run past the last supported date
        task = Task(id=self.next_id(), title=title, due=due, tags=tags or [], every=every)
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
        if task.done:
            return task  # completing twice must not create a second follow-up task
        if task.every is not None and task.due is not None:
            follow_up = Task(
                id=self.next_id(),
                title=task.title,
                due=self._next_due(task.due, task.every),
                tags=list(task.tags),
                every=task.every,
            )
            self.tasks.append(follow_up)
        task.done = True
        self.save()
        return task

    @staticmethod
    def _next_due(due: date, every: str) -> date:
        try:
            return due + parse_recurrence(every)
        except OverflowError:
            raise ValueError(f"Next due date after {due} is out of range") from None

    def list_tasks(self, include_done: bool = False) -> list[Task]:
        tasks = [task for task in self.tasks if include_done or not task.done]
        # Undated tasks go last; None cannot be compared with a date.
        return sorted(tasks, key=lambda task: (task.due is None, task.due or date.max))

    def overdue(self, today: date, grace: timedelta) -> list[Task]:
        return [
            task
            for task in self.tasks
            if not task.done and task.due is not None and task.due + grace < today
        ]
