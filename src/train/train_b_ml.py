"""Train the B-ML utterance tagger.

Usage::

    python -m src.train.train_b_ml --labels data/labels/utterances_gold.csv            # with context
    python -m src.train.train_b_ml --labels data/labels/utterances_gold.csv --no-context
    python -m src.train.train_b_ml --make-provisional   # dev only: B-Regex tags on data/raw -> provisional CSV

Without ``--labels`` the gold file is used when it exists, else the provisional file (created on demand).
Saves ``models/b_ml_tagger.joblib`` (or ``_nocontext``) plus a ``.json`` metadata file.
The evaluator calls :func:`src.approach_b.taggers.ml_tagger.train` per leave-one-template-out fold.
"""
from __future__ import annotations

import argparse
import csv
import json
import time
from pathlib import Path
from typing import Any

from src.approach_b.taggers import ml_tagger, regex_tagger
from src.config import ROOT, settings
from src.core.types import TagLabel
from src.io.loader import load_call

GOLD = ROOT / "data" / "labels" / "utterances_gold.csv"
PROVISIONAL = ROOT / "data" / "labels" / "utterances_provisional.csv"
TAG_COLS = [t.value for t in TagLabel]


def read_rows(path: Path) -> list[dict[str, Any]]:
    """Read a label CSV (utterances_gold format)."""
    with open(path, encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def make_provisional(out: Path = PROVISIONAL) -> Path:
    """Write PROVISIONAL utterance labels = B-Regex tags (conf >= tag_min_confidence) on data/raw.

    Development only: these are not gold labels and must never be used for reported numbers.
    """
    tm = json.loads((ROOT / "data" / "labels" / "templates.json").read_text(encoding="utf-8"))
    min_conf = settings()["thresholds"]["tag_min_confidence"]
    rows = []
    for cid, tid in sorted(tm.items()):
        call = load_call(ROOT / "data" / "raw" / f"{cid}.json")
        tags = [t for t in regex_tagger.tag(call) if t.confidence >= min_conf]
        for u in call.utterances:
            mine = [t for t in tags if t.idx == u.idx]
            row: dict[str, Any] = {"template_id": tid, "call_id": cid, "idx": u.idx, "speaker": u.speaker, "text": u.text}
            for col in TAG_COLS:
                row[col] = int(any(t.label.value == col for t in mine))
            row["factor"] = next((t.attrs["factor"] for t in mine if t.attrs.get("factor")), "")
            row["target"] = next((t.attrs["target"] for t in mine if t.attrs.get("target")), "")
            row["generic"] = int(any(t.attrs.get("generic") for t in mine if t.label == TagLabel.SENSITIVE))
            row["notes"] = "PROVISIONAL: B-Regex output, not gold"
            rows.append(row)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return out


def main() -> None:
    """CLI entry point."""
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--labels", type=Path, default=None)
    ap.add_argument("--context", dest="context", action="store_true", default=True)
    ap.add_argument("--no-context", dest="context", action="store_false")
    ap.add_argument("--make-provisional", action="store_true")
    ap.add_argument("--out", type=Path, default=None)
    a = ap.parse_args()
    if a.make_provisional:
        print(f"wrote {make_provisional()} (PROVISIONAL, dev only)")
        return
    labels = a.labels
    if labels is None:
        if GOLD.exists():
            labels = GOLD
        else:
            labels = PROVISIONAL if PROVISIONAL.exists() else make_provisional()
            print("WARNING: utterances_gold.csv not found; training on PROVISIONAL labels (development only).")
    rows = read_rows(labels)
    t0 = time.time()
    model = ml_tagger.train(rows, context=a.context, label_source=str(labels))
    out = a.out or (ml_tagger.MODEL_PATH if a.context else ml_tagger.MODEL_PATH_NOCTX)
    ml_tagger.save(model, out)
    meta = {"labels": str(labels), "provisional": "provisional" in str(labels).lower(), "context": a.context,
            "n_rows": len(rows), "n_calls": len({r["call_id"] for r in rows}),
            "positives": {t: sum(int(float(r.get(t, 0) or 0)) for r in rows) for t in TAG_COLS},
            "trained_tags": sorted(model.classifiers), "calibrated": model.calibrated, "notes": model.notes,
            "features": "tfidf word 1-2 + char_wb 2-5; LogisticRegression(class_weight=balanced) per tag",
            "attributes": "keyword rules from config via regex_tagger helpers", "train_seconds": round(time.time() - t0, 2),
            "seed": settings().get("seed", 42)}
    Path(out).with_suffix(".json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(json.dumps(meta, indent=2))


if __name__ == "__main__":
    main()
