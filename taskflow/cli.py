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
    line = f"[{status}] {task.id:>3}  {due:<10}  {task.title} {tags}".rstrip()
    if task.every:
        line += f" (every {task.every})"
    return line


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="taskflow", description="A small task manager.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    add = sub.add_parser("add", help="Add a task")
    add.add_argument("title")
    add.add_argument("--due", help="Due date, YYYY-MM-DD")
    add.add_argument("--tag", action="append", default=[], help="Tag (repeatable)")
    add.add_argument("--every", help="Repeat interval in whole days, e.g. 3d, 2w (needs --due)")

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
        try:
            task = store.add(args.title, due, args.tag, args.every)
        except ValueError as error:
            add.error(str(error))
        print(f"Added task {task.id}: {task.title}")
    elif args.cmd == "list":
        for task in store.list_tasks(include_done=args.all):
            print(format_task(task))
    elif args.cmd == "done":
        try:
            task = store.complete(args.id)
        except (KeyError, ValueError) as error:
            print(error, file=sys.stderr)
            return 1
        print(f"Completed task {task.id}: {task.title}")
    elif args.cmd == "overdue":
        for task in store.overdue(date.today(), parse_interval(args.grace)):
            print(format_task(task))
    return 0
