# taskflow

A small command-line task manager written in Python (standard library only).

## Usage

```bash
python -m taskflow add "Write report" --due 2027-01-10 --tag work
python -m taskflow list
python -m taskflow list --all
python -m taskflow done 1
python -m taskflow overdue --grace 2d
python -m taskflow add "Water plants" --due 2027-01-10 --every 3d
```

### Recurring tasks

`--every` makes a task repeat and requires `--due`. Intervals use the same format as `--grace`, but must be a positive number of whole days (`3d`, `2w` or `48h`).

Marking a recurring task done keeps it in history and creates a new open task with the same title, tags and interval. The new due date is the previous due date plus the interval, regardless of when you completed it.

Tasks are stored in `~/.taskflow.json`. Set the `TASKFLOW_STORE` environment variable to use another file.

## Development

```bash
pip install -r requirements-dev.txt
pytest -q
```
