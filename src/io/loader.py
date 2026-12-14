"""Layer 1 loading: schema validation, wrapper unwrapping, speaker mapping, sorting, warnings.

Never raises on recoverable problems; it fixes them and records a warning. Raises
:class:`CallLoadError` (with a user-facing message) only when no call can be built.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Union

from src.config import load_yaml
from src.core.types import Call, Speaker, Utterance

WRAPPER_KEYS = ("utterances", "conversation", "transcript", "messages", "turns", "data", "dialogue")


class CallLoadError(ValueError):
    """The input cannot be turned into a call (invalid JSON, wrong top-level type, ...)."""


def map_speaker(raw: Any) -> Speaker:
    """Map a raw speaker label to Agent / Customer / Unknown using ``config/patterns/speakers.yaml``."""
    if raw is None:
        return "Unknown"
    key = re.sub(r"[\s_\-]*\d+$", "", str(raw).strip().lower()).strip()
    key = re.sub(r"[_\-]+", " ", key)
    cfg = load_yaml("patterns/speakers.yaml")
    if key in cfg["agent"]:
        return "Agent"
    if key in cfg["customer"]:
        return "Customer"
    return "Unknown"


def _to_float(v: Any) -> float | None:
    """Cast a time value to float; None if impossible or not finite."""
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _parse(source: Union[str, bytes, Path, list, dict]) -> Any:
    """Turn a path / bytes / JSON string / already-parsed object into Python data."""
    if isinstance(source, (list, dict)):
        return source
    if isinstance(source, Path):
        source = source.read_bytes()
    if isinstance(source, bytes):
        try:
            source = source.decode("utf-8-sig")
        except UnicodeDecodeError as e:
            raise CallLoadError(f"File is not UTF-8 text: {e}") from e
    try:
        return json.loads(source)
    except json.JSONDecodeError as e:
        raise CallLoadError(f"Invalid JSON at line {e.lineno}, column {e.colno}: {e.msg}") from e


def load_call(source: Union[str, bytes, Path, list, dict], call_id: str | None = None) -> Call:
    """Load and clean one call.

    Args:
        source: a file path, raw bytes, a JSON string, or parsed JSON.
        call_id: call id; defaults to the filename stem for paths, else ``"uploaded"``.
    """
    if call_id is None:
        call_id = source.stem if isinstance(source, Path) else "uploaded"
    data = _parse(source)
    warnings: list[str] = []

    # E01: dict wrapper
    if isinstance(data, dict):
        key = next((k for k in WRAPPER_KEYS if isinstance(data.get(k), list)), None)
        if key is None:
            raise CallLoadError(
                "Expected a JSON list of utterances (or an object with an 'utterances' / 'conversation' list); "
                f"got an object with keys {sorted(data)[:8]}."
            )
        warnings.append(f"Unwrapped utterance list from top-level key '{key}'.")
        data = data[key]
    if not isinstance(data, list):
        raise CallLoadError(f"Expected a JSON list of utterances; got {type(data).__name__}.")

    rows: list[dict[str, Any]] = []
    times_ok = True
    for i, item in enumerate(data):
        if not isinstance(item, dict):
            warnings.append(f"Utterance {i}: not an object ({type(item).__name__}); skipped.")
            continue
        text = item.get("text")
        if text is None or not isinstance(text, (str, int, float)) or not str(text).strip():
            warnings.append(f"Utterance {i}: empty or missing 'text'; skipped.")
            continue
        raw_spk = item.get("speaker")
        spk = map_speaker(raw_spk)
        if raw_spk not in ("Agent", "Customer"):
            if spk == "Unknown":
                warnings.append(f"Utterance {i}: speaker {raw_spk!r} not recognised; excluded from attribution.")
            else:
                warnings.append(f"Utterance {i}: speaker {raw_spk!r} mapped to {spk}.")
        s, e = _to_float(item.get("stime")), _to_float(item.get("etime"))
        if isinstance(item.get("stime"), str) or isinstance(item.get("etime"), str):
            if s is not None and e is not None:
                warnings.append(f"Utterance {i}: times given as strings; cast to numbers.")
        if s is None or (s is not None and s < 0):
            times_ok = False
            warnings.append(f"Utterance {i}: missing, invalid or negative 'stime'.")
        if e is None:
            e = s
        elif s is not None and s > e:
            warnings.append(f"Utterance {i}: stime > etime; etime set to stime.")
            e = s
        rows.append({"orig_idx": i, "raw_speaker": "" if raw_spk is None else str(raw_spk), "speaker": spk,
                     "text": str(text).strip(), "stime": s, "etime": e})

    if times_ok:
        order = sorted(range(len(rows)), key=lambda k: (rows[k]["stime"], k))  # stable: ties keep list order (E06)
        if order != list(range(len(rows))):
            warnings.append("Utterances were out of time order; re-sorted by stime.")
        rows = [rows[k] for k in order]
    else:
        warnings.append("Some times are unusable; kept the original list order and used positions as times.")
        for k, r in enumerate(rows):
            r["stime"] = float(k)
            r["etime"] = float(k)

    utts = [Utterance(idx=k, **r) for k, r in enumerate(rows)]
    known = {u.speaker for u in utts if u.speaker != "Unknown"}
    if not utts:
        warnings.append("Insufficient conversation: no usable utterances.")
    elif len(known) < 2:
        warnings.append("Insufficient conversation: only one speaker (voicemail / IVR?).")
    return Call(call_id=call_id, utterances=utts, warnings=warnings)


def load_dir(directory: Union[str, Path]) -> list[Call]:
    """Load every ``*.json`` in a directory, sorted by filename."""
    return [load_call(p) for p in sorted(Path(directory).glob("*.json"))]
