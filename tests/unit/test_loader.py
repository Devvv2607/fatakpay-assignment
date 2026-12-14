"""Layer 1 loader: fixtures E01–E07."""
from __future__ import annotations

import pytest

from src.io.loader import CallLoadError, load_call, map_speaker
from tests.conftest import EDGE


def _load(fid):
    return load_call(EDGE / f"{fid}.json")


@pytest.mark.parametrize("fid", ["E01", "E03", "E03b", "E04", "E05", "E31"])
def test_expected_warning(fid, expected):
    call = _load(fid)
    assert any(expected[fid]["warning_contains"] in w for w in call.warnings), call.warnings


def test_e02_invalid_json_clear_error():
    with pytest.raises(CallLoadError, match="Invalid JSON"):
        _load("E02")


@pytest.mark.parametrize("bad", ['"just a string"', "42", '{"foo": 1}', "null"])
def test_non_list_json_clear_error(bad):
    with pytest.raises(CallLoadError):
        load_call(bad)


def test_e04_skips_empty_text(expected):
    assert len(_load("E04").utterances) == expected["E04"]["n_utterances"]


def test_e05_bad_times_fall_back_to_list_order(expected):
    call = _load("E05")
    assert len(call.utterances) == expected["E05"]["n_utterances"]
    assert [u.orig_idx for u in call.utterances] == [0, 1, 2, 3]
    assert any("strings" in w for w in call.warnings)


def test_e06_ties_keep_list_order(expected):
    assert [u.text for u in _load("E06").utterances] == expected["E06"]["order"]


def test_resort_by_stime_with_warning():
    data = [{"speaker": "Customer", "text": "b", "stime": 5, "etime": 6},
            {"speaker": "Agent", "text": "a", "stime": 1, "etime": 2}]
    call = load_call(data)
    assert [u.text for u in call.utterances] == ["a", "b"]
    assert any("re-sorted" in w for w in call.warnings)


def test_e07_speaker_variants(expected):
    assert [u.speaker for u in _load("E07").utterances] == expected["E07"]["speakers"]


@pytest.mark.parametrize("raw,want", [("agent", "Agent"), ("AGENT", "Agent"), ("Agent 1", "Agent"),
                                      ("Collection Agent", "Agent"), ("Executive", "Agent"), ("Caller", "Agent"),
                                      ("customer", "Customer"), ("Borrower", "Customer"), ("Client", "Customer"),
                                      ("User", "Customer"), ("Unknown", "Unknown"), ("Speaker 1", "Unknown"),
                                      ("IVR", "Unknown"), (None, "Unknown")])
def test_map_speaker(raw, want):
    assert map_speaker(raw) == want


def test_raw_dataset_loads_cleanly():
    from src.io.loader import load_dir
    calls = load_dir("data/raw")
    assert len(calls) == 100
    assert all(not c.warnings for c in calls)
