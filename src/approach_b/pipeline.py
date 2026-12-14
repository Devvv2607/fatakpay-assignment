"""Approach B pipeline: tagger (regex | ml | llm | cascade) -> deterministic decide -> DetectionResult.

Confidence (documented choice)
    * profanity: max confidence of the PROFANE / ABUSE_THREAT tags of the flagged speaker(s); when nothing is
      flagged, 1 - (max PROFANE / ABUSE_THREAT probability seen) for ML / cascade, None for regex / LLM.
    * compliance, violation: min confidence among the first violating SENSITIVE tag and the state-changing tags
      (VERIFY_ASK, VERIFY_GIVEN, VERIFY_FAILED, READOUT_CONFIRM, THIRD_PARTY, NAME_CONFIRMED) up to that line.
      compliance, clean with a disclosure: min confidence of the state-changing tags up to the verifying answer.
      compliance, no disclosure: 1 - max SENSITIVE probability seen for ML / cascade, None otherwise.
"""
from __future__ import annotations

from typing import Any

from src.approach_b import cascade
from src.approach_b.decide import decide_compliance, decide_profanity
from src.approach_b.taggers import llm_tagger, ml_tagger, regex_tagger
from src.config import settings
from src.core.types import Call, DetectionResult, Tag, TagLabel

CONFIDENCE_TYPE = {
    "regex": "heuristic rule strength",
    "ml": "calibrated probability",
    "llm": "LLM self-reported, uncalibrated",
    "cascade": "mixed (per-tag source)",
}
STATE_LABELS = {TagLabel.VERIFY_ASK, TagLabel.VERIFY_GIVEN, TagLabel.VERIFY_FAILED, TagLabel.READOUT_CONFIRM,
                TagLabel.THIRD_PARTY, TagLabel.NAME_CONFIRMED}


def get_tags(call: Call, method: str, **kw: Any) -> tuple[list[Tag], dict[str, Any]]:
    """Run the chosen tagger. Returns (tags, info). LLM method raises LLMUnavailable without a key."""
    if method == "regex":
        return regex_tagger.tag(call), {}
    if method == "ml":
        tags, probs = ml_tagger.tag(call, return_probs=True, model=kw.get("ml_model"))
        return tags, {"probs": probs}
    if method == "llm":
        extra = {"cache_only": True} if kw.get("cache_only") else {}
        return llm_tagger.tag(call, model=kw.get("model"), **extra)
    if method == "cascade":
        extra = {"cache_only": True} if kw.get("cache_only") else {}
        return cascade.tag(call, llm_band=kw.get("llm_band"), ml_model=kw.get("ml_model"),
                           use_llm=kw.get("use_llm", True), model=kw.get("model"), **extra)
    raise ValueError(f"unknown method {method!r}")


def _max_prob(info: dict[str, Any], labels: set[str]) -> float | None:
    """Max ML probability for the given labels over all utterances, if probabilities exist."""
    probs = info.get("probs")
    if not probs:
        return None
    vals = [p.get(l, 0.0) for p in probs for l in labels]
    return max(vals) if vals else 0.0


def _min_conf(tags: list[Tag], upto: int, min_conf: float, extra: Tag | None = None) -> float | None:
    """Min confidence of state-changing tags at or before ``upto`` (plus ``extra``)."""
    vals = [t.confidence for t in tags if t.label in STATE_LABELS and t.idx <= upto and t.confidence >= min_conf]
    if extra is not None:
        vals.append(extra.confidence)
    return round(min(vals), 4) if vals else None


def detect(call: Call, task: str, method: str, **kw: Any) -> DetectionResult:
    """Detect profanity or a compliance violation with approach B.

    Args:
        call: the cleaned call.
        task: "profanity" | "compliance".
        method: "regex" | "ml" | "llm" | "cascade".
        **kw: ``ml_model`` (fitted BMLModel, for CV folds), ``llm_band`` (cascade sweep),
            ``use_llm`` (cascade only; False skips the LLM stage, used by the evaluator's ``--no-llm``),
            ``model`` (LLM model override for llm / cascade), ``cache_only`` (llm / cascade: cached responses only).

    Raises:
        LLMUnavailable: method "llm" with no key / provider down (cascade degrades instead).
    """
    cfg = settings()
    min_conf = cfg["thresholds"]["tag_min_confidence"]
    tags, info = get_tags(call, method, **kw)
    res = DetectionResult(call_id=call.call_id, task=task, approach="B", method=method, present=False,
                          confidence_type=CONFIDENCE_TYPE[method])
    res.degraded = bool(info.get("degraded", False))
    res.chunked = bool(info.get("chunked", False))
    res.model = info.get("model")
    res.prompt_version = info.get("prompt_version")
    res.tokens_in = int(info.get("tokens_in", 0) or 0)
    res.tokens_out = int(info.get("tokens_out", 0) or 0)
    res.cost_usd = float(info.get("cost_usd", 0.0) or 0.0)
    res.warnings += list(info.get("warnings", []))
    if method == "cascade":
        res.warnings.append(f"cascade: {info.get('n_to_llm', 0)}/{len(call.utterances)} utterances "
                            f"({info.get('frac_to_llm', 0.0):.3f}) sent to LLM")

    if task == "profanity":
        dec = decide_profanity(call, tags, cfg)
        flagged = [s for s, d in dec.items() if d.present]
        res.present = bool(flagged)
        res.speakers = flagged  # type: ignore[assignment]
        res.per_speaker = {s: {"present": d.present, "severity": d.severity, "target": d.target,
                               "confidence": round(d.confidence, 4) if d.present else None, "masked": d.masked}
                           for s, d in dec.items()}
        res.evidence = [e for s in ("Agent", "Customer") for e in dec[s].evidence]
        res.evidence.sort(key=lambda e: e.idx)
        if flagged:
            res.severity = "both" if len({dec[s].severity for s in flagged}) > 1 else dec[flagged[0]].severity
            tg = {dec[s].target for s in flagged}
            res.target = "person" if "person" in tg else next(iter(tg))
            res.confidence = round(max(dec[s].confidence for s in flagged), 4)
            res.reason = "; ".join(f"{s}: {dec[s].severity} ({len(dec[s].evidence)} line(s))" for s in flagged)
        else:
            mp = _max_prob(info, {"PROFANE", "ABUSE_THREAT"})
            res.confidence = round(1 - mp, 4) if mp is not None else None
            res.reason = "No profane or abusive language attributed to either speaker."
        return res

    if task != "compliance":
        raise ValueError(f"unknown task {task!r}")
    dec = decide_compliance(call, tags, cfg)
    res.present = dec.present
    res.evidence = dec.violations
    res.state_trace = dec.state_trace
    res.reason = dec.reason
    res.warnings += dec.notes + [f"flag:{f}" for f in dec.flags]
    if dec.present:
        v0 = dec.violations[0]
        sens = [t for t in tags if t.idx == v0.idx and t.label == TagLabel.SENSITIVE and t.confidence >= min_conf]
        first = max(sens, key=lambda t: t.confidence) if sens else None
        res.confidence = _min_conf(tags, v0.idx, min_conf, first)
        res.speakers = ["Agent"]
    elif dec.first_disclosure is not None and dec.verified_at is not None:
        res.confidence = _min_conf(tags, dec.verified_at, min_conf)
    else:
        mp = _max_prob(info, {"SENSITIVE"})
        res.confidence = round(1 - mp, 4) if mp is not None else None
    return res
