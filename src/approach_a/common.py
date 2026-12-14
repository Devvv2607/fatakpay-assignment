"""Helpers shared by the three Approach A detectors (evidence building, empty results)."""
from __future__ import annotations

from typing import Optional

from src.core.types import Call, DetectionResult, Evidence

SPEAKERS = ("Agent", "Customer")


def evidence(call: Call, idx: int, span: Optional[tuple[int, int]] = None, tags: Optional[list[str]] = None,
             reason: str = "") -> Evidence:
    """Build an :class:`Evidence` for utterance ``idx`` of ``call``."""
    u = call.utterances[idx]
    return Evidence(idx=u.idx, speaker=u.speaker, stime=u.stime, etime=u.etime, text=u.text, span=span,
                    tags=list(tags or []), reason=reason)


def empty_per_speaker() -> dict[str, dict]:
    """Per-speaker profanity dict with nothing flagged."""
    return {s: {"present": False, "severity": None, "target": None, "confidence": 0.0, "evidence_idx": []}
            for s in SPEAKERS}


def base_result(call: Call, task: str, method: str, **kw) -> DetectionResult:
    """A negative DetectionResult skeleton for Approach A."""
    res = DetectionResult(call_id=call.call_id, task=task, approach="A", method=method, present=False, **kw)
    if task == "profanity" and not res.per_speaker:
        res.per_speaker = empty_per_speaker()
    return res
