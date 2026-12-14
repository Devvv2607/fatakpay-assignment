"""B-ML: utterance-level multi-label classifier (Layer 2, approach B).

Model
    One shared TF-IDF feature space (word 1-2 grams + char_wb 2-5 grams) and one
    ``LogisticRegression(class_weight="balanced")`` per tag (one-vs-rest).
    Input text = ``"<speaker> || <previous utterance text> || <current text>"``; with ``context=False``
    (ablation) the previous utterance is left out.

Calibration
    ``CalibratedClassifierCV(method="sigmoid", cv=3)`` when the tag has >= 3 positives and >= 3 negatives
    in training; otherwise the raw LR probability is used and a note is recorded in ``model.notes``.
    Tags with a single class in training are skipped (never emitted) with a note.

Attributes (factor, target, generic, kind)
    Keyword rules from ``config/`` via the regex tagger helpers (no separate classifiers):
    ``factor`` from the agent ask patterns (``regex_tagger.ask_factor``) or, for VERIFY_GIVEN, the shape of
    the answer to the preceding ask; ``kind`` / ``generic`` from the sensitive patterns; ``target`` from the
    lexicon ``target_hint``. Missing -> left out (decide falls back to the asked factor) or "unspecified".

Spans
    The regex-located span for the same label on the same line when one exists, else the whole
    utterance ``(0, len(text))``.

``confidence`` = calibrated probability (also in ``attrs["prob"]``).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import joblib
import numpy as np
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion

from src.approach_b.decide import ALLOWED_SPEAKERS
from src.approach_b.taggers import regex_tagger
from src.config import ROOT, settings
from src.core.types import Call, Tag, TagLabel

TAGS = [t.value for t in TagLabel]
MODEL_PATH = ROOT / "models" / "b_ml_tagger.joblib"
MODEL_PATH_NOCTX = ROOT / "models" / "b_ml_tagger_nocontext.joblib"
SOURCE = "ml"


def make_text(speaker: str, prev_text: str, text: str, context: bool = True) -> str:
    """Build the classifier input string."""
    if context:
        return f"{speaker} || {prev_text or ''} || {text}"
    return f"{speaker} || {text}"


@dataclass
class BMLModel:
    """Fitted B-ML tagger: shared vectorizer + one classifier per tag."""

    vectorizer: Any
    classifiers: dict[str, Any]
    context: bool = True
    notes: list[str] = field(default_factory=list)
    calibrated: dict[str, bool] = field(default_factory=dict)
    n_train: int = 0
    label_source: str = ""

    def predict_proba(self, texts: list[str]) -> dict[str, np.ndarray]:
        """{tag: P(tag | text)} for every trained tag."""
        X = self.vectorizer.transform(texts)
        return {t: clf.predict_proba(X)[:, 1] for t, clf in self.classifiers.items()}


def _rows_with_prev(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add ``prev_text`` (previous utterance of the same call) to each row."""
    by_call: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_call[str(r["call_id"])].append(r)
    out = []
    for rs in by_call.values():
        prev = ""
        for r in sorted(rs, key=lambda r: int(r["idx"])):
            out.append({**r, "prev_text": r.get("prev_text", prev)})
            prev = str(r["text"])
    return out


def train(rows: list[dict[str, Any]], context: bool = True, seed: int | None = None,
          label_source: str = "") -> BMLModel:
    """Fit the tagger on utterance rows.

    Args:
        rows: dicts with ``call_id, idx, speaker, text`` and one 0/1 column per TagLabel
            (the ``utterances_gold.csv`` format). ``prev_text`` is derived from ``idx`` order when absent.
        context: include the previous utterance in the input.
        seed: random seed (default: settings ``seed``).
        label_source: free text recorded in the model (e.g. the label file name).
    """
    seed = settings().get("seed", 42) if seed is None else seed
    rows = _rows_with_prev(rows)
    texts = [make_text(str(r["speaker"]), str(r.get("prev_text", "")), str(r["text"]), context) for r in rows]
    vec = FeatureUnion([
        ("word", TfidfVectorizer(analyzer="word", ngram_range=(1, 2), min_df=1, sublinear_tf=True, lowercase=True)),
        ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), min_df=1, sublinear_tf=True, lowercase=True)),
    ])
    X = vec.fit_transform(texts)
    model = BMLModel(vectorizer=vec, classifiers={}, context=context, n_train=len(rows), label_source=label_source)
    for t in TAGS:
        y = np.array([int(float(r.get(t, 0) or 0)) for r in rows])
        pos, neg = int(y.sum()), int(len(y) - y.sum())
        if pos == 0 or neg == 0:
            model.notes.append(f"{t}: single class in training (pos={pos}, neg={neg}); skipped.")
            continue
        base = LogisticRegression(class_weight="balanced", max_iter=2000, C=4.0, random_state=seed)
        if pos >= 3 and neg >= 3:
            clf = CalibratedClassifierCV(base, method="sigmoid", cv=3)
            model.calibrated[t] = True
        else:
            clf = base
            model.calibrated[t] = False
            model.notes.append(f"{t}: only {pos} positives; uncalibrated LR probability.")
        clf.fit(X, y)
        model.classifiers[t] = clf
    return model


def save(model: BMLModel, path: str | Path) -> None:
    """Persist a model with joblib."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, path)


@lru_cache(maxsize=4)
def load(path: str | Path | None = None, context: bool = True) -> BMLModel:
    """Load the default (or given) model; raises FileNotFoundError with a hint if not trained."""
    p = Path(path) if path else (MODEL_PATH if context else MODEL_PATH_NOCTX)
    if not p.exists():
        raise FileNotFoundError(f"B-ML model not found at {p}. Train it: python -m src.train.train_b_ml --labels <csv>")
    return joblib.load(p)


# --------------------------------------------------------------------------- attributes / spans

def _attrs_for(label: str, call: Call, idx: int, regex_by: dict[tuple[int, str], Tag],
               asked: str | None) -> tuple[dict[str, Any], tuple[int, int] | None]:
    """Keyword-rule attributes and the regex span (if any) for an ML tag."""
    u = call.utterances[idx]
    rt = regex_by.get((idx, label))
    attrs: dict[str, Any] = {}
    span = rt.span if rt else None
    if rt:
        attrs.update({k: v for k, v in rt.attrs.items() if k in ("factor", "target", "generic", "kind", "masked")})
    if label in ("VERIFY_ASK", "READOUT_CONFIRM") and "factor" not in attrs:
        af = regex_tagger.ask_factor(u.text)
        attrs["factor"] = af[0] if af else "unspecified"
    elif label == "VERIFY_GIVEN" and "factor" not in attrs and asked:
        g = regex_tagger._given_factor(u.text, asked)
        if g:
            attrs["factor"] = g[0]
    elif label == "SENSITIVE" and "kind" not in attrs:
        sm = regex_tagger.sensitive_matches(u.text)
        if sm:
            kinds = sorted({s[1] for s in sm})
            attrs["kind"] = "+".join(kinds)
            attrs["generic"] = kinds == ["generic"]
            span = span or min(sm, key=lambda s: s[0][0])[0]
        else:
            attrs.update(kind="unspecified", generic=False)
    elif label in ("PROFANE", "ABUSE_THREAT") and "target" not in attrs:
        pm = [m for m in regex_tagger.profanity_matches(u.text) if m[1].value == label]
        attrs["target"] = pm[0][3].get("target", "unspecified") if pm else "unspecified"
        if pm:
            span = span or pm[0][0]
    return attrs, span


def tag(call: Call, return_probs: bool = False, model: BMLModel | None = None, context: bool = True,
        threshold: float = 0.5) -> list[Tag] | tuple[list[Tag], list[dict[str, float]]]:
    """Tag every utterance with the ML classifier.

    Args:
        call: the call.
        return_probs: also return per-utterance ``{tag: prob}`` dicts (used by the cascade).
        model: a fitted model (default: ``models/b_ml_tagger.joblib`` or the no-context variant).
        context: which default model to load when ``model`` is None.
        threshold: emit a tag when its probability is >= this.
    """
    model = model or load(None, context)
    utts = call.utterances
    if not utts:
        return ([], []) if return_probs else []
    texts = [make_text(u.speaker, utts[i - 1].text if i else "", u.text, model.context) for i, u in enumerate(utts)]
    probs = model.predict_proba(texts)
    per_utt = [{t: float(p[i]) for t, p in probs.items()} for i in range(len(utts))]
    regex_by = {(t.idx, t.label.value): t for t in regex_tagger.tag(call)}
    tags: list[Tag] = []
    asked: str | None = None
    for i, u in enumerate(utts):
        for t, p in per_utt[i].items():
            label = TagLabel(t)
            if p < threshold or u.speaker not in ALLOWED_SPEAKERS[label]:
                continue
            attrs, span = _attrs_for(t, call, i, regex_by, asked)
            attrs["prob"] = round(p, 4)
            tags.append(Tag(idx=i, label=label, confidence=round(p, 4), span=span or (0, len(u.text)), attrs=attrs,
                            source=SOURCE, reason=f"ML P({t})={p:.2f}"))
        if u.speaker == "Agent":
            af = regex_tagger.ask_factor(u.text)
            asked = af[0] if af else None
    return (tags, per_utt) if return_probs else tags
