from datetime import timedelta

import pytest

from taskflow.core.intervals import parse_interval


@pytest.mark.parametrize(
    "text, expected",
    [("12h", timedelta(hours=12)), ("3d", timedelta(days=3)), ("2w", timedelta(weeks=2)), (" 1D ", timedelta(days=1))],
)
def test_parse_interval(text, expected):
    assert parse_interval(text) == expected


@pytest.mark.parametrize("text", ["", "3", "d3", "3 months", "-1d"])
def test_parse_interval_rejects_bad_input(text):
    with pytest.raises(ValueError):
        parse_interval(text)
