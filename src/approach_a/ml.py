"""Approach A, method ML: call-level TF-IDF + calibrated logistic regression (order-blind by design).

Models are trained by :mod:`src.train.train_a_ml` and loaded lazily from ``models/``. A bag of n-grams
cannot tell "verified, then disclosed" from "disclosed, then verified"; that is the point of the
A-vs-B comparison. Evidence lines are the utterances whose text alone scores highest under the same model
(an explanation aid, not part of the decision).
"""
from __future__ import annotations

from typing import Any, Optional

import joblib

from src.approach_a.common import SPEAKERS, base_result, evidence
from src.core.types import Call, DetectionResult
from src.train.train_a_ml import MODEL_DIR, TASKS, AModel

CONF_TYPE = "calibrated probability (CalibratedClassifierCV)"
_MODELS: Optional[dict[str, AModel]] = None


def load_models(force: bool = False) -> Optional[dict[str, AModel]]:
    """Load the three saved models (cached); None if any is missing."""
    global _MODELS
    if _MODELS is not None and not force:
        return _MODELS
    paths = {n: MODEL_DIR / f"a_ml_{n}.joblib" for n in TASKS}
    if not all(p.exists() for p in paths.values()):
        return None
    _MODELS = {n: joblib.load(p) for n, p in paths.items()}
    return _MODELS


def set_models(models: Optional[dict[str, AModel]]) -> None:
    """Inject in-memory models (used by the evaluator inside CV folds and by tests)."""
    global _MODELS
    _MODELS = models


def _top_lines(model: AModel, call: Call, speaker: Optional[str], k: int = 2) -> list[tuple[int, float]]:
    """Utterances (of ``speaker`` or Agent for compliance) ranked by single-line model score."""
    us = [u for u in call.utterances if (speaker is None or u.speaker == speaker)]
    if not us:
        return []
    texts = [u.text if speaker else f"{u.speaker}: {u.text}" for u in us]
    probs = model.predict_proba(texts)[:, 1]
    ranked = sorted(zip([u.idx for u in us], probs), key=lambda t: -t[1])
    return [(i, float(p)) for i, p in ranked[:k]]


def _conf_note(model: AModel) -> str:
    """Confidence-type string reflecting any calibration fallback."""
    return CONF_TYPE if model.calibrated else "uncalibrated probability (" + "; ".join(model.notes) + ")"


def detect(call: Call, task: str) -> DetectionResult:
    """Run A-ML on one call. Returns present=False with a warning if models are not trained."""
    from src.train.train_a_ml import call_text, VIEW  # noqa: PLC0415

    if task not in ("profanity", "compliance"):
        raise ValueError(f"unknown task {task!r}")
    models = load_models()
    res = base_result(call, task, "ml", confidence_type=CONF_TYPE)
    if models is None:
        res.warnings.append("A-ML model not trained: run `python -m src.train.train_a_ml --labels <csv>`.")
        res.reason = "model not trained"
        res.degraded = True
        return res
    threshold = 0.5
    if task == "profanity":
        for spk, name in (("Agent", "profanity_agent"), ("Customer", "profanity_customer")):
            m = models[name]
            text = call_text(call, VIEW[name])
            if not text.strip():
                p = 0.0
            else:
                p = float(m.predict_proba([text])[0, 1])
            present = p >= threshold
            ev = _top_lines(m, call, spk, k=1) if present else []
            res.per_speaker[spk] = {"present": present, "severity": None, "target": None,
                                    "confidence": round(p if present else 1 - p, 3), "p_positive": round(p, 3),
                                    "evidence_idx": [i for i, _ in ev]}
            for i, lp in ev:
                res.evidence.append(evidence(call, i, None, ["ML_TOP_LINE"],
                                             f"highest-scoring {spk} line (line-alone p={lp:.2f})"))
            for note in m.notes:
                res.warnings.append(f"{name}: {note}")
        flagged = [s for s in SPEAKERS if res.per_speaker[s]["present"]]
        res.present = bool(flagged)
        res.speakers = flagged  # type: ignore[assignment]
        res.confidence = (max(res.per_speaker[s]["confidence"] for s in flagged) if flagged
                          else min(res.per_speaker[s]["confidence"] for s in SPEAKERS))
        res.confidence_type = _conf_note(models["profanity_agent"])
        res.reason = (f"Call-level classifier: P(agent)={res.per_speaker['Agent']['p_positive']}, "
                      f"P(customer)={res.per_speaker['Customer']['p_positive']}.")
    else:
        m = models["compliance"]
        p = float(m.predict_proba([call_text(call, "whole")])[0, 1]) if call.utterances else 0.0
        res.present = p >= threshold
        res.confidence = round(p if res.present else 1 - p, 3)
        res.confidence_type = _conf_note(m)
        if res.present:
            res.speakers = ["Agent"]
            agent_lines = [u.idx for u in call.utterances if u.speaker == "Agent"]
            ranked = [t for t in _top_lines(m, call, None, k=len(call.utterances)) if t[0] in agent_lines][:2]
            for i, lp in ranked:
                res.evidence.append(evidence(call, i, None, ["ML_TOP_LINE"], f"highest-scoring agent line (p={lp:.2f})"))
        res.reason = f"Call-level classifier (order-blind): P(violation)={p:.3f}."
        for note in m.notes:
            res.warnings.append(f"compliance: {note}")
    res.evidence.sort(key=lambda e: e.idx)
    return res


def info() -> dict[str, Any]:
    """Short description of the loaded models (for the app)."""
    models = load_models()
    if models is None:
        return {"trained": False}
    return {"trained": True, **{n: {"n": m.n, "n_pos": m.n_pos, "calibrated": m.calibrated} for n, m in models.items()}}
