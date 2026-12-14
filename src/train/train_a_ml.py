"""Train Approach A ML models (call-level, order-blind TF-IDF + logistic regression).

Three binary models:

* ``profanity_agent``: all Agent text of a call concatenated -> ``agent_profane``
* ``profanity_customer``: all Customer text -> ``customer_profane``
* ``compliance``: whole call, speaker-prefixed lines -> ``compliance_violation``

Features: word 1-2 grams + char_wb 2-5 grams. Classifier: LogisticRegression(class_weight="balanced"),
calibrated with CalibratedClassifierCV (sigmoid, cv = min(3, smallest class count)). If the smallest class
has fewer than 2 examples the model is left uncalibrated; if only one class is present a constant model is
used. Every such fallback is recorded in the model's ``notes``.

CLI::

    python -m src.train.train_a_ml --labels data/labels/calls_gold.csv [--train-calls calls.json]

Saves ``models/a_ml_{profanity_agent,profanity_customer,compliance}.joblib`` + ``models/a_ml_meta.json``.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.calibration import CalibratedClassifierCV
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import FeatureUnion, Pipeline

from src.config import ROOT, settings
from src.core.types import Call
from src.io.loader import load_call

MODEL_DIR = ROOT / "models"
RAW_DIR = ROOT / "data" / "raw"
TASKS: dict[str, str] = {  # model name -> label column
    "profanity_agent": "agent_profane",
    "profanity_customer": "customer_profane",
    "compliance": "compliance_violation",
}


def call_text(call: Call, view: str) -> str:
    """Text view of a call for one model: ``agent``, ``customer`` or ``whole`` (speaker-prefixed)."""
    if view == "agent":
        return " \n ".join(u.text for u in call.utterances if u.speaker == "Agent")
    if view == "customer":
        return " \n ".join(u.text for u in call.utterances if u.speaker == "Customer")
    return " \n ".join(f"{u.speaker}: {u.text}" for u in call.utterances)


VIEW = {"profanity_agent": "agent", "profanity_customer": "customer", "compliance": "whole"}


@dataclass
class ConstantModel:
    """Predicts one class with probability 1 (used when a training fold has a single class)."""

    value: int

    def predict_proba(self, texts: list[str]) -> np.ndarray:
        """Return [[P(0), P(1)]] rows."""
        p1 = float(self.value)
        return np.array([[1.0 - p1, p1] for _ in texts])


@dataclass
class AModel:
    """A fitted model plus how it was built."""

    name: str
    estimator: Any
    calibrated: bool
    n: int
    n_pos: int
    notes: list[str] = field(default_factory=list)

    def predict_proba(self, texts: list[str]) -> np.ndarray:
        """P(class) for each text, columns [0, 1]."""
        return self.estimator.predict_proba(texts)


def _pipeline() -> Pipeline:
    """TF-IDF (word 1-2 + char_wb 2-5) -> balanced logistic regression."""
    seed = settings().get("seed", 42)
    feats = FeatureUnion([
        ("word", TfidfVectorizer(analyzer="word", ngram_range=(1, 2), lowercase=True, sublinear_tf=True)),
        ("char", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), lowercase=True, sublinear_tf=True)),
    ])
    return Pipeline([("tfidf", feats),
                     ("lr", LogisticRegression(class_weight="balanced", max_iter=2000, random_state=seed))])


def fit_one(name: str, texts: list[str], y: list[int]) -> AModel:
    """Fit one calibrated model, with fallbacks for tiny / single-class data."""
    y_arr = np.asarray(y, dtype=int)
    n_pos = int(y_arr.sum())
    counts = [int((y_arr == 0).sum()), n_pos]
    if min(counts) == 0:
        val = int(n_pos > 0)
        return AModel(name, ConstantModel(val), False, len(y), n_pos,
                      [f"single class in training data; constant prediction {val}"])
    k = min(3, min(counts))
    if k < 2:
        est = _pipeline().fit(texts, y_arr)
        return AModel(name, est, False, len(y), n_pos,
                      [f"smallest class has {min(counts)} example(s); uncalibrated LogisticRegression probabilities"])
    est = CalibratedClassifierCV(_pipeline(), method="sigmoid", cv=k).fit(texts, y_arr)
    notes = [f"CalibratedClassifierCV(sigmoid, cv={k})"]
    return AModel(name, est, True, len(y), n_pos, notes)


def load_calls(call_ids: list[str], raw_dir: Path = RAW_DIR) -> dict[str, Call]:
    """Load calls by id from ``data/raw``."""
    return {cid: load_call(raw_dir / f"{cid}.json") for cid in call_ids}


def train(call_ids: list[str], labels_df: pd.DataFrame, calls: Optional[dict[str, Call]] = None) -> dict[str, AModel]:
    """Fit the three A-ML models on ``call_ids`` (used by the evaluator inside each CV fold).

    Args:
        call_ids: training call ids (must appear in ``labels_df.call_id``).
        labels_df: columns call_id, agent_profane, customer_profane, compliance_violation.
        calls: optional pre-loaded calls by id; otherwise loaded from ``data/raw``.
    """
    lab = labels_df.set_index("call_id")
    ids = [c for c in call_ids if c in lab.index]
    calls = calls if calls is not None else load_calls(ids)
    models: dict[str, AModel] = {}
    for name, col in TASKS.items():
        texts = [call_text(calls[c], VIEW[name]) for c in ids]
        y = [int(lab.loc[c, col]) for c in ids]
        models[name] = fit_one(name, texts, y)
    return models


def predict_proba(models: dict[str, AModel], call: Call, name: str) -> float:
    """P(positive) of model ``name`` for one call."""
    return float(models[name].predict_proba([call_text(call, VIEW[name])])[0, 1])


def save(models: dict[str, AModel], label_file: str, model_dir: Path = MODEL_DIR) -> Path:
    """Write the models and ``a_ml_meta.json``; returns the metadata path."""
    model_dir.mkdir(parents=True, exist_ok=True)
    for name, m in models.items():
        joblib.dump(m, model_dir / f"a_ml_{name}.joblib")
    meta = {
        "sklearn_version": sklearn.__version__,
        "label_file": label_file,
        "provisional_labels": "provisional" in Path(label_file).name,
        "date": dt.datetime.now().isoformat(timespec="seconds"),
        "models": {n: {"n": m.n, "n_pos": m.n_pos, "calibrated": m.calibrated, "notes": m.notes}
                   for n, m in models.items()},
    }
    p = model_dir / "a_ml_meta.json"
    p.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return p


def main(argv: Optional[list[str]] = None) -> None:
    """CLI entry point."""
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--labels", default=None, help="calls CSV (default: calls_gold.csv, else calls_provisional.csv)")
    ap.add_argument("--train-calls", default=None, help="optional JSON list of call ids (or split.json)")
    args = ap.parse_args(argv)
    labels = args.labels
    if labels is None:
        gold = ROOT / "data/labels/calls_gold.csv"
        labels = str(gold if gold.exists() else ROOT / "data/labels/calls_provisional.csv")
    df = pd.read_csv(labels)
    ids = list(df["call_id"])
    if args.train_calls:
        data = json.loads(Path(args.train_calls).read_text(encoding="utf-8"))
        ids = data["train_calls"] if isinstance(data, dict) else list(data)
    if "provisional" in Path(labels).name:
        print("WARNING: training on PROVISIONAL labels (development only; not for reported metrics).")
    # import by module path so pickled classes are src.train.train_a_ml.* (not __main__.*)
    from src.train import train_a_ml as mod  # noqa: PLC0415

    models = mod.train(ids, df)
    meta = mod.save(models, str(Path(labels).as_posix()))
    for n, m in models.items():
        print(f"{n}: n={m.n} pos={m.n_pos} calibrated={m.calibrated} notes={m.notes}")
    print(f"saved models to {MODEL_DIR} ({meta.name})")


if __name__ == "__main__":
    main()
