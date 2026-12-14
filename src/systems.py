"""Registry of the 7 systems. The app and the evaluator only ever call :func:`run`.

Contract each module must implement (all return ``DetectionResult`` and never raise on a valid ``Call``;
LLM methods raise ``src.llm.client.LLMUnavailable`` when no key / provider down, which callers handle):

* ``src.approach_a.regex.detect(call, task)``
* ``src.approach_a.ml.detect(call, task)``
* ``src.approach_a.llm.detect(call, task)``
* ``src.approach_b.pipeline.detect(call, task, method)`` with method in regex | ml | llm | cascade
  (B taggers: ``src.approach_b.taggers.{regex,ml,llm}_tagger.tag(call) -> list[Tag]``; cascade in
  ``src.approach_b.cascade``; decisions always via ``src.approach_b.decide``).

``task`` is ``"profanity"`` or ``"compliance"``.
"""
from __future__ import annotations

import importlib
import time
from typing import Literal

from src.core.types import Call, DetectionResult

Task = Literal["profanity", "compliance"]

SYSTEMS: dict[str, tuple[str, str]] = {
    "A-Regex": ("A", "regex"),
    "A-ML": ("A", "ml"),
    "A-LLM": ("A", "llm"),
    "B-Regex": ("B", "regex"),
    "B-ML": ("B", "ml"),
    "B-LLM": ("B", "llm"),
    "B-Cascade": ("B", "cascade"),
}
LLM_SYSTEMS = {"A-LLM", "B-LLM"}


def run(call: Call, task: Task, approach: str, method: str) -> DetectionResult:
    """Run one system on one call and stamp latency if the module did not."""
    t0 = time.perf_counter()
    if approach == "A":
        mod = importlib.import_module(f"src.approach_a.{method}")
        res: DetectionResult = mod.detect(call, task)
    elif approach == "B":
        mod = importlib.import_module("src.approach_b.pipeline")
        res = mod.detect(call, task, method)
    else:
        raise ValueError(f"unknown approach {approach!r}")
    if not res.latency_ms:
        res.latency_ms = (time.perf_counter() - t0) * 1000
    res.warnings = list(dict.fromkeys(call.warnings + res.warnings))
    return res


def run_named(call: Call, task: Task, name: str) -> DetectionResult:
    """Run a system by its display name, e.g. ``"B-Cascade"``."""
    approach, method = SYSTEMS[name]
    return run(call, task, approach, method)
