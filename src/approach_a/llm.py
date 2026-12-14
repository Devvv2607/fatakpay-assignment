"""Approach A, method LLM: the model reads the whole PII-masked call and returns the final verdict.

* ONE request per call (per window) covers BOTH tasks: ``prompts/a_llm_combined.md`` (version a-llm-combined-v1)
  returns ``{"profanity": {...}, "compliance": {...}}``. ``detect(call, task)`` sends (or reads from the cache) that
  combined request and returns the requested task; the other task for the same call is then a cache hit.
  (The older single-task prompts ``a_llm_profanity.md`` / ``a_llm_compliance.md`` are kept for reference only.)
* ``model`` override per call, else :func:`src.llm.client.resolve_model` (setter / env LLM_MODEL_OVERRIDE / settings).
* Output is validated (E33): indices must be in range, quotes are relocated in the original text with
  ``fix_span``; invalid evidence is dropped with a warning. Verdicts are taken as given.
* Long calls are split into overlapping windows (``llm.token_budget_per_window``, ~4 chars/token) and the
  verdicts are OR-ed (``chunked=True``).
* :class:`src.llm.client.LLMUnavailable` propagates (no key / provider down); callers show a message.
"""
from __future__ import annotations

from typing import Any, Optional

from src.annotation.prelabel import names_in
from src.approach_a.common import SPEAKERS, base_result, evidence
from src.config import settings
from src.core.types import Call, DetectionResult
from src.llm import client
from src.llm.validate import LLMOutputError, fix_span, valid_index
from src.preprocess.mask import mask_pii

CONF_TYPE = "LLM self-reported, uncalibrated"
CHARS_PER_TOKEN = 4
OVERLAP = 2  # utterances shared by consecutive windows
USER_TEMPLATE = "Analyse this call and reply with the JSON object only.\n\n{transcript}"
PROMPT_NAME = "a_llm_combined"
TASKS = ("profanity", "compliance")


def masked_lines(call: Call) -> list[str]:
    """One ``[idx] Speaker: masked text`` line per utterance."""
    names = names_in(call)
    return [f"[{u.idx}] {u.speaker}: {mask_pii(u.text, names)}" for u in call.utterances]


def windows(lines: list[str], prompt_chars: int, budget_tokens: Optional[int] = None) -> list[list[str]]:
    """Split lines into overlapping windows whose prompt + transcript fit the token budget."""
    budget = (budget_tokens or int(settings()["llm"]["token_budget_per_window"])) * CHARS_PER_TOKEN - prompt_chars
    budget = max(budget, 400)
    if sum(len(x) + 1 for x in lines) <= budget:
        return [lines]
    out: list[list[str]] = []
    start = 0
    while start < len(lines):
        size, end = 0, start
        while end < len(lines) and (size + len(lines[end]) + 1 <= budget or end == start):
            size += len(lines[end]) + 1
            end += 1
        out.append(lines[start:end])
        if end >= len(lines):
            break
        start = max(end - OVERLAP, start + 1)
    return out


def _wrap(lines: list[str]) -> str:
    return "<transcript>\n" + "\n".join(lines) + "\n</transcript>"


def _clean_evidence(call: Call, items: Any, res: DetectionResult, speaker: Optional[str], tag: str) -> list[int]:
    """Validate LLM evidence items, append valid ones to ``res.evidence``; returns kept indices."""
    kept: list[int] = []
    n = len(call.utterances)
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            res.warnings.append(f"Dropped malformed evidence item {it!r}.")
            continue
        idx = it.get("idx")
        if isinstance(idx, str) and idx.strip().isdigit():
            idx = int(idx.strip())
        if not valid_index(idx, n):
            res.warnings.append(f"Dropped LLM evidence with invalid line index {it.get('idx')!r}.")
            continue
        u = call.utterances[idx]
        if speaker and u.speaker != speaker:
            res.warnings.append(f"Dropped LLM evidence idx {idx}: line is spoken by {u.speaker}, not {speaker}.")
            continue
        quote = str(it.get("quote") or "")
        span = fix_span(u.text, it.get("span"), quote) if quote else None
        if quote and span is None:
            res.warnings.append(f"LLM quote not found verbatim in line {idx} (masked text?); line kept without span.")
        res.evidence.append(evidence(call, idx, span, [tag], str(it.get("reason") or quote)))
        kept.append(idx)
    return kept


def _conf(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return min(max(f, 0.0), 1.0)


def _stamp(res: DetectionResult, responses: list[client.LLMResponse]) -> None:
    """Copy model / usage fields from the LLM responses."""
    res.model = responses[0].model
    res.prompt_version = responses[0].prompt_version
    res.latency_ms = sum(r.latency_ms for r in responses)
    res.tokens_in = sum(r.tokens_in for r in responses)
    res.tokens_out = sum(r.tokens_out for r in responses)
    res.cost_usd = sum(r.cost_usd for r in responses)
    res.confidence_type = CONF_TYPE


def build_requests(call: Call) -> list[tuple[str, str, str]]:
    """The exact (system, user, prompt_version) requests A-LLM sends for this call (one per window)."""
    system, version = client.read_prompt(PROMPT_NAME)
    wins = windows(masked_lines(call), len(system) + len(USER_TEMPLATE))
    return [(system, USER_TEMPLATE.format(transcript=_wrap(w)), version) for w in wins]


def _run(call: Call, model: Optional[str] = None,
         cache_only: bool = False) -> tuple[list[client.LLMResponse], bool]:
    """Send the (possibly windowed) combined request; returns responses and whether it was chunked."""
    reqs = build_requests(call)
    kw: dict[str, Any] = {"cache_only": True} if cache_only else {}
    resps = [client.complete_json(system, user, version, model=model, tag="a_llm_combined",
                                  item_id=f"{call.call_id}#w{i}", **kw)
             for i, (system, user, version) in enumerate(reqs)]
    return resps, len(reqs) > 1


def _task_data(r: client.LLMResponse, task: str, res: DetectionResult) -> dict[str, Any]:
    """The ``task`` sub-object of a combined response (falls back to a flat single-task object)."""
    d = r.data if isinstance(r.data, dict) else {}
    sub = d.get(task)
    if isinstance(sub, dict):
        return sub
    flat_keys = ("agent", "customer") if task == "profanity" else ("violation",)
    if any(k in d for k in flat_keys):
        res.warnings.append(f"LLM output has no '{task}' wrapper; read as a flat {task} object.")
        return d
    res.warnings.append(f"LLM output missing '{task}' object; treated as not present.")
    return {}


def _profanity(call: Call, model: Optional[str] = None, cache_only: bool = False) -> DetectionResult:
    res = base_result(call, "profanity", "llm")
    resps, chunked = _run(call, model, cache_only)
    _stamp(res, resps)
    res.chunked = chunked
    pdata = [_task_data(r, "profanity", res) for r in resps]
    for spk in SPEAKERS:
        key = spk.lower()
        present, sev, tgt, confs, idxs = False, None, None, [], []
        for pd_ in pdata:
            d = pd_.get(key)
            if not isinstance(d, dict):
                res.warnings.append(f"LLM output missing '{key}' object; treated as not present.")
                continue
            if d.get("present") is True:
                present = True
                sev = sev or d.get("severity")
                tgt = tgt or d.get("target")
                idxs += _clean_evidence(call, d.get("evidence"), res, spk, "LLM_PROFANITY")
            c = _conf(d.get("confidence"))
            if c is not None:
                confs.append(c)
        res.per_speaker[spk] = {"present": present, "severity": sev if present else None,
                                "target": tgt if present else None,
                                "confidence": max(confs) if confs else None, "evidence_idx": sorted(set(idxs))}
        if present and not idxs:
            res.warnings.append(f"LLM flagged {spk} but gave no valid evidence line.")
    flagged = [s for s in SPEAKERS if res.per_speaker[s]["present"]]
    res.present = bool(flagged)
    res.speakers = flagged  # type: ignore[assignment]
    if flagged:
        res.severity = res.per_speaker[flagged[0]]["severity"]
        res.target = res.per_speaker[flagged[0]]["target"]
    cs = [res.per_speaker[s]["confidence"] for s in (flagged or SPEAKERS) if res.per_speaker[s]["confidence"] is not None]
    res.confidence = max(cs) if cs else None
    res.reason = ("LLM verdict: profanity by " + ", ".join(flagged) + ".") if flagged else "LLM verdict: no profanity."
    if chunked:
        res.warnings.append(f"Long call split into {len(resps)} windows; per-speaker verdicts OR-ed.")
    res.evidence.sort(key=lambda e: e.idx)
    return res


def _compliance(call: Call, model: Optional[str] = None, cache_only: bool = False) -> DetectionResult:
    res = base_result(call, "compliance", "llm")
    resps, chunked = _run(call, model, cache_only)
    _stamp(res, resps)
    res.chunked = chunked
    confs: list[float] = []
    verified_at: list[int] = []
    for r in resps:
        d = _task_data(r, "compliance", res)
        if "violation" not in d:
            res.warnings.append("LLM output missing 'violation'; treated as no violation.")
        if d.get("violation") is True:
            res.present = True
            kept = _clean_evidence(call, d.get("evidence"), res, None, "LLM_DISCLOSURE")
            if not kept:
                res.warnings.append("LLM reported a violation but gave no valid evidence line.")
        v = d.get("verified_at_idx")
        if v is not None:
            if valid_index(v, len(call.utterances)):
                verified_at.append(v)
            else:
                res.warnings.append(f"Dropped invalid verified_at_idx {v!r}.")
        c = _conf(d.get("confidence"))
        if c is not None:
            confs.append(c)
    res.confidence = max(confs) if confs else None
    if res.present:
        res.speakers = ["Agent"]
    vtxt = f" Verified at line {min(verified_at)}." if verified_at else " No verification found."
    res.reason = ("LLM verdict: disclosure before verification." if res.present
                  else "LLM verdict: no disclosure before verification.") + vtxt
    if chunked:
        res.warnings.append(f"Long call split into {len(resps)} windows; verdicts OR-ed (cross-window "
                            "verification context may be lost).")
    res.evidence.sort(key=lambda e: e.idx)
    return res


def detect(call: Call, task: str, model: Optional[str] = None, cache_only: bool = False) -> DetectionResult:
    """Run A-LLM on one call. Raises ``LLMUnavailable`` when no key / provider down (or, with ``cache_only``,
    when the combined request is not cached).

    One combined request answers both tasks; asking for the second task of the same call is a cache hit.
    ``model`` pins the model (recorded in ``result.model``). Unparseable model output (after the client's one
    JSON retry) gives a degraded negative result with a warning.
    """
    if task not in ("profanity", "compliance"):
        raise ValueError(f"unknown task {task!r}")
    if not call.utterances:
        res = base_result(call, task, "llm", confidence_type=CONF_TYPE)  # type: ignore[arg-type]
        res.reason = "No usable utterances; LLM not called."
        return res
    try:
        return (_profanity(call, model, cache_only) if task == "profanity"
                else _compliance(call, model, cache_only))
    except LLMOutputError as e:
        res = base_result(call, task, "llm", confidence_type=CONF_TYPE, degraded=True)  # type: ignore[arg-type]
        res.warnings.append(f"LLM output could not be parsed as JSON ({e}); no verdict.")
        res.reason = "LLM output invalid"
        return res
