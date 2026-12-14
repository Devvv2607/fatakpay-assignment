"""Export the blind subset (15 calls, one per template, spread across templates) for call-level labeling.

The blind subset is labelled BEFORE any LLM pre-labels exist (rigor rule 2).
"""
from __future__ import annotations

import csv
import json
import random
from collections import defaultdict
from pathlib import Path

from src.config import settings
from src.eval.eda import load_calls

N_BLIND = 15
OUT = Path("data/labels/blind_calls.csv")


def main() -> None:
    """Pick one random call from each of 15 templates (seeded) and write a labeling CSV."""
    rng = random.Random(settings()["seed"])
    tmpl = json.loads(Path("data/labels/templates.json").read_text(encoding="utf-8"))
    by_t: dict[str, list[str]] = defaultdict(list)
    for cid, t in sorted(tmpl.items()):
        by_t[t].append(cid)
    templates = sorted(by_t)
    chosen_t = sorted(rng.sample(templates, min(N_BLIND, len(templates))))
    calls = load_calls()
    rows = []
    for t in chosen_t:
        cid = rng.choice(by_t[t])
        transcript = "\n".join(f"[{i}] {u['speaker']}: {u['text']}" for i, u in enumerate(calls[cid]))
        rows.append({"template_id": t, "call_id": cid, "transcript": transcript,
                     "agent_profane": "", "customer_profane": "", "compliance_violation": "",
                     "uncertain": "", "notes": ""})
    with open(OUT, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    skipped = sorted(set(templates) - set(chosen_t))
    print(f"wrote {OUT}: {len(rows)} calls from templates {chosen_t}; template(s) not in blind set: {skipped}")


if __name__ == "__main__":
    main()
