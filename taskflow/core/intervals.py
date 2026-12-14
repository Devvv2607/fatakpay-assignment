"""Helpers for converting human-friendly interval strings such as '12h', '3d' or '2w'."""

import re
from datetime import timedelta

_UNITS = {"h": "hours", "d": "days", "w": "weeks"}
_PATTERN = re.compile(r"^\s*(\d+)\s*([hdw])\s*$")


def parse_interval(text: str) -> timedelta:
    match = _PATTERN.match(text.lower())
    if not match:
        raise ValueError(f"Invalid interval: {text!r} (use e.g. 12h, 3d, 2w)")
    amount, unit = match.groups()
    return timedelta(**{_UNITS[unit]: int(amount)})


def parse_recurrence(text: str) -> timedelta:
    """Parse the interval of a recurring task.

    Due dates have no time of day, so the interval must be a positive number of whole days.
    """
    try:
        interval = parse_interval(text)
    except OverflowError:
        raise ValueError(f"Interval too large: {text!r}") from None
    if not interval or interval % timedelta(days=1):
        raise ValueError(f"Invalid repeat interval: {text!r} (must be whole days, e.g. 3d or 2w)")
    return interval
