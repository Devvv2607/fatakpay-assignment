import argparse
import sys
from datetime import date

from .core.intervals import parse_interval
from .models import Task
from .store import TaskStore


def format_task(task: Task) -> str:
    status = "x" if task.done else " "
    due = task.due.isoformat() if task.due else "-"
    tags = " ".join(f"#{tag}" for tag in task.tags)
    interval = f" every {task.recur_interval}" if task.recur_interval else ""
    return f"[{status}] {task.id:>3}  {due:<10}  {task.title} {tags}{interval}".rstrip()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="taskflow", description="A small task manager.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    add = sub.add_parser("add", help="Add a task")
    add.add_argument("title")
    add.add_argument("--due", help="Due date, YYYY-MM-DD")
    add.add_argument("--tag", action="append", default=[], help="Tag (repeatable)")
    add.add_argument("--every", help="Recurrence interval, e.g. 3d, 2w")

    lst = sub.add_parser("list", help="List open tasks")
    lst.add_argument("--all", action="store_true", help="Include completed tasks")

    done = sub.add_parser("done", help="Mark a task as done")
    done.add_argument("id", type=int)

    overdue = sub.add_parser("overdue", help="List overdue tasks")
    overdue.add_argument("--grace", default="0d", help="Grace period, e.g. 12h, 3d, 2w")

    args = parser.parse_args(argv)
    store = TaskStore()

    if args.cmd == "add":
        due = date.fromisoformat(args.due) if args.due else None
        recur_interval = args.every if hasattr(args, 'every') else None
        # Validate the interval format if provided
        if recur_interval:
            try:
                parse_interval(recur_interval)
            except ValueError as e:
                print(e, file=sys.stderr)
                return 1
        task = store.add(args.title, due, args.tag, recur_interval)
        print(f"Added task {task.id}: {task.title}")
    elif args.cmd == "list":
        for task in store.list_tasks(include_done=args.all):
            print(format_task(task))
    elif args.cmd == "done":
        try:
            task = store.complete(args.id)
        except KeyError as error:
            print(error, file=sys.stderr)
            return 1
        print(f"Completed task {task.id}: {task.title}")
    elif args.cmd == "overdue":
        for task in store.overdue(date.today(), parse_interval(args.grace)):
            print(format_task(task))
    return 0
