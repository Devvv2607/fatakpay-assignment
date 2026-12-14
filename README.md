# taskflow

A small command-line task manager written in Python (standard library only).

## Usage

```bash
python -m taskflow add "Write report" --due 2027-01-10 --tag work
python -m taskflow list
python -m taskflow list --all
python -m taskflow done 1
python -m taskflow overdue --grace 2d
```

Tasks are stored in `~/.taskflow.json`. Set the `TASKFLOW_STORE` environment variable to use another file.

## Development

```bash
pip install -r requirements-dev.txt
pytest -q
```
