"""Shared test helpers."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.core.types import Call, Tag, TagLabel, Utterance  # noqa: E402

EDGE = ROOT / "tests" / "fixtures" / "edge"


def make_call(*lines: tuple[str, str]) -> Call:
    """Build a Call from (speaker, text) pairs."""
    return Call(call_id="t", utterances=[
        Utterance(idx=i, orig_idx=i, speaker=s, raw_speaker=s, text=t, stime=i * 3.0, etime=i * 3.0 + 2)
        for i, (s, t) in enumerate(lines)])


def make_tags(*specs) -> list[Tag]:
    """Build tags from (idx, LABEL[, attrs]) tuples; attrs['span'] becomes Tag.span."""
    out = []
    for spec in specs:
        idx, label = spec[0], spec[1]
        attrs = dict(spec[2]) if len(spec) > 2 else {}
        span = tuple(attrs.pop("span")) if "span" in attrs else None
        conf = attrs.pop("confidence", 1.0)
        out.append(Tag(idx=idx, label=TagLabel(label), attrs=attrs, span=span, confidence=conf))
    return out


@pytest.fixture(scope="session")
def expected() -> dict:
    """Edge-fixture expectations."""
    return json.loads((EDGE / "expected.json").read_text(encoding="utf-8"))
