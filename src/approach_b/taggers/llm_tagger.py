"""B-LLM: LLM utterance tagger (Layer 2, approach B). The LLM never returns the call verdict.

* Prompt ``prompts/b_llm_tagger.md`` (version header), PII-masked, delimiter-wrapped transcript
  (``src.annotation.prelabel`` masking / name extraction reused).
* Output validated (E33): code fences / prose stripped by ``extract_json``; bad indices, unknown labels and
  wrong-speaker tags dropped and logged in ``info["warnings"]``; spans relocated from the verbatim quote on the
  original text (``fix_span``), else the whole utterance.
* Long calls: overlapping windows of utterances (global indices kept); tags merged by (idx, label) with the
  highest confidence kept; ``chunked=True``.
* Confidence = LLM self-reported (uncalibrated).

Raises ``src.llm.client.LLMUnavailable`` when there is no key / the provider is down.
"""
from __future__ import annotations

import time
from typing import Any

from src.annotation.prelabel import names_in
from src.approach_b.decide import ALLOWED_SPEAKERS
from src.config import settings
from src.core.types import Call, Tag, TagLabel, Utterance
from src.llm import client
from src.llm.validate import LLMOutputError, extract_json, fix_span, valid_index
from src.preprocess.mask import mask_pii

PROMPT_NAME = "b_llm_tagger"
SOURCE = "llm"
OVERLAP = 4
ATTR_KEYS = ("factor", "target", "kind", "generic", "masked")


def window_transcript(call: Call, utts: list[Utterance]) -> str:
    """Masked, delimiter-wrapped transcript of a subset of utterances (global indices)."""
    names = names_in(call)
    body = "\n".join(f"[{u.idx}] {u.speaker}: {mask_pii(u.text, names)}" for u in utts)
    return f"<transcript>\n{body}\n</transcript>"


def windows(call: Call, budget_tokens: int | None = None, overlap: int = OVERLAP) -> list[list[Utterance]]:
    """Split utterances into overlapping windows whose rough token size (chars/4) fits the budget."""
    budget = budget_tokens or settings()["llm"].get("token_budget_per_window", 6000)
    utts = call.utterances
    est = [len(u.text) // 4 + 8 for u in utts]
    if sum(est) <= budget:
        return [utts]
    out: list[list[Utterance]] = []
    start = 0
    while start < len(utts):
        size, end = 0, start
        while end < len(utts) and (size + est[end] <= budget or end == start):
            size += est[end]
            end += 1
        out.append(utts[start:end])
        if end >= len(utts):
            break
        start = max(end - overlap, start + 1)
    return out


def _span_from_quote(text: str, quote: str | None, span: Any) -> tuple[int, int]:
    """Locate the quote on the ORIGINAL text; fall back to the longest unmasked chunk, then the whole line."""
    s = fix_span(text, span if quote is None else None, quote)
    if s:
        return s
    if quote:
        import re

        chunks = sorted((c.strip() for c in re.split(r"\[[A-Z_0-9]+\]", quote)), key=len, reverse=True)
        for c in chunks:
            if len(c) >= 4:
                pos = text.lower().find(c.lower())
                if pos >= 0:
                    return (pos, pos + len(c))
    return (0, len(text))


def parse(call: Call, data: Any, allowed_idx: set[int] | None = None) -> tuple[list[Tag], list[str]]:
    """Validate parsed LLM JSON into Tags; returns (tags, problems)."""
    problems: list[str] = []
    tags: list[Tag] = []
    n = len(call.utterances)
    items = data.get("utterances", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
    if not isinstance(items, list):
        return [], ["'utterances' is not a list"]
    for item in items:
        if not isinstance(item, dict):
            problems.append(f"non-object item {item!r:.40}")
            continue
        idx = item.get("idx")
        if not valid_index(idx, n):
            problems.append(f"bad idx {idx!r}")
            continue
        if allowed_idx is not None and idx not in allowed_idx:
            continue  # outside this window / not an uncertain line in the cascade: ignored silently
        u = call.utterances[idx]
        for t in item.get("tags", []) or []:
            if not isinstance(t, dict):
                problems.append(f"idx {idx}: non-object tag")
                continue
            label = str(t.get("label", "")).upper().strip()
            try:
                lab = TagLabel(label)
            except ValueError:
                problems.append(f"idx {idx}: unknown label {label!r}")
                continue
            if u.speaker not in ALLOWED_SPEAKERS[lab]:
                problems.append(f"idx {idx}: {label} not allowed for {u.speaker}")
                continue
            try:
                conf = float(t.get("confidence", 0.8))
            except (TypeError, ValueError):
                conf = 0.8
            conf = min(max(conf, 0.0), 1.0)
            attrs = {k: t[k] for k in ATTR_KEYS if k in t and t[k] not in (None, "")}
            if "generic" in attrs:
                attrs["generic"] = bool(attrs["generic"]) and str(attrs["generic"]).lower() != "false"
            attrs["llm_confidence"] = conf
            span = _span_from_quote(u.text, t.get("quote"), t.get("span"))
            tags.append(Tag(idx=idx, label=lab, confidence=conf, span=span, attrs=attrs, source=SOURCE,
                            reason=str(item.get("reason", ""))[:300] or f"LLM: {label}"))
    return tags, problems


def _merge(tags: list[Tag]) -> list[Tag]:
    """Merge duplicate (idx, label, span-start) tags from overlapping windows; keep the highest confidence."""
    best: dict[tuple[int, str, int], Tag] = {}
    for t in tags:
        k = (t.idx, t.label.value, t.span[0] if t.span else -1)
        if k not in best or t.confidence > best[k].confidence:
            best[k] = t
    return sorted(best.values(), key=lambda t: (t.idx, t.span[0] if t.span else 0))


def build_requests(call: Call) -> list[tuple[str, str, str]]:
    """The exact (system, user, prompt_version) requests B-LLM sends for this call (one per window).

    The cascade sends exactly these too (whole call; filtering to uncertain lines happens after the response),
    so a cascade run reuses the cached B-LLM responses.
    """
    if not call.utterances:
        return []
    system, version = client.read_prompt(PROMPT_NAME)
    return [(system, window_transcript(call, w), version) for w in windows(call)]


def tag(call: Call, only_idx: set[int] | None = None, model: str | None = None,
        cache_only: bool = False) -> tuple[list[Tag], dict[str, Any]]:
    """Tag a call with the LLM.

    Args:
        call: the call (the whole call is always sent for context).
        only_idx: if given, only tags on these utterance indices are accepted (cascade). The request itself
            is identical with or without it (same cache key).
        model: override the model (else :func:`src.llm.client.resolve_model`).
        cache_only: serve from the response cache only; a miss raises LLMUnavailable (no request sent).

    Returns:
        (tags, info) where info has model, prompt_version, tokens_in/out, latency_ms, cost_usd, chunked, warnings.

    Raises:
        LLMUnavailable: no key or provider failure.
    """
    system, version = client.read_prompt(PROMPT_NAME)
    info: dict[str, Any] = {"model": client.resolve_model(model), "prompt_version": version, "tokens_in": 0,
                            "tokens_out": 0, "latency_ms": 0.0, "cost_usd": 0.0, "chunked": False, "warnings": [],
                            "n_windows": 0}
    if not call.utterances:
        return [], info
    wins = windows(call)
    info["chunked"] = len(wins) > 1
    info["n_windows"] = len(wins)
    all_tags: list[Tag] = []
    t0 = time.perf_counter()
    kw: dict[str, Any] = {"cache_only": True} if cache_only else {}
    for wi, w in enumerate(wins):
        user = window_transcript(call, w)
        try:
            resp = client.complete_json(system, user, prompt_version=version, model=model, tag="b_llm_tagger",
                                        item_id=f"{call.call_id}#w{wi}", **kw)
        except LLMOutputError as e:
            info["warnings"].append(f"LLM output unparseable for window {w[0].idx}-{w[-1].idx}: {e}")
            continue
        info["model"] = resp.model
        info["tokens_in"] += resp.tokens_in
        info["tokens_out"] += resp.tokens_out
        info["cost_usd"] += resp.cost_usd
        data = resp.data
        if isinstance(data, str):
            try:
                data = extract_json(data)
            except LLMOutputError as e:
                info["warnings"].append(f"LLM output unparseable: {e}")
                continue
        allowed = {u.idx for u in w}
        if only_idx is not None:
            allowed &= set(only_idx)
        tags, problems = parse(call, data, allowed)
        if problems:
            info["warnings"].append(f"LLM output: dropped {len(problems)} invalid item(s): {'; '.join(problems[:5])}")
        all_tags.extend(tags)
    info["latency_ms"] = (time.perf_counter() - t0) * 1000
    return _merge(all_tags), info
