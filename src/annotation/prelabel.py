"""LLM pre-labeling of utterance tags for human review (Phase 3).

Template labeling (approved): only one representative call per template is sent to the LLM; the
reviewed tags are later propagated to every call of the template by utterance index (the skeletons
are identical by construction). Output: ``data/labels/utterances_prelabel.csv``.
Run: ``python -m src.annotation.prelabel``.
"""
from __future__ import annotations

import csv
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from src.core.types import Call, TagLabel
from src.io.loader import load_call
from src.llm.client import complete_json_many, read_prompt
from src.llm.validate import fix_span, valid_index
from src.preprocess.mask import mask_pii

OUT = Path("data/labels/utterances_prelabel.csv")
TAG_COLS = [t.value for t in TagLabel]


def names_in(call: Call) -> list[str]:
    """Person names mentioned in the call (for masking)."""
    found: set[str] = set()
    for u in call.utterances:
        found.update(re.findall(r"\b(?:Mr|Ms|Mrs)\.?\s+([A-Z][a-z]+)", u.text))
        found.update(re.findall(r"looking for ([A-Z][a-z]+)", u.text))
        found.update(re.findall(r"is this ([A-Z][a-z]+)\?", u.text))
    return sorted(found)


def masked_transcript(call: Call) -> str:
    """Delimited, PII-masked transcript with utterance indices."""
    names = names_in(call)
    body = "\n".join(f"[{u.idx}] {u.speaker}: {mask_pii(u.text, names)}" for u in call.utterances)
    return f"<transcript>\n{body}\n</transcript>"


def blind_call_ids() -> set[str]:
    """Call ids in the blind subset (never pre-labelled before the human's blind labels are saved)."""
    p = Path("data/labels/blind_calls.csv")
    return {r["call_id"] for r in csv.DictReader(open(p, encoding="utf-8"))} if p.exists() else set()


def blind_labels_saved() -> bool:
    """True once every blind row has its three label columns filled."""
    p = Path("data/labels/blind_calls.csv")
    if not p.exists():
        return False
    rows = list(csv.DictReader(open(p, encoding="utf-8")))
    return bool(rows) and all(r.get(k, "").strip() for r in rows
                              for k in ("agent_profane", "customer_profane", "compliance_violation"))


def representatives(exclude: set[str] | None = None) -> dict[str, str]:
    """{template_id: representative call_id}: first call id of each template not in ``exclude``.

    Templates whose only calls are excluded are skipped.
    """
    exclude = exclude or set()
    tm = json.loads(Path("data/labels/templates.json").read_text(encoding="utf-8"))
    by_t: dict[str, list[str]] = defaultdict(list)
    for cid, t in sorted(tm.items()):
        by_t[t].append(cid)
    out = {}
    for t, ids in sorted(by_t.items()):
        free = [c for c in ids if c not in exclude]
        if free:
            out[t] = free[0]
    return out


def parse_tags(call: Call, data: Any) -> tuple[dict[int, list[dict[str, Any]]], dict[int, str], list[str]]:
    """Validate LLM output against the call; drop bad indices / labels (logged)."""
    problems: list[str] = []
    out: dict[int, list[dict[str, Any]]] = defaultdict(list)
    reasons: dict[int, str] = {}
    n = len(call.utterances)
    for item in (data or {}).get("utterances", []) if isinstance(data, dict) else []:
        idx = item.get("idx")
        if not valid_index(idx, n):
            problems.append(f"bad idx {idx!r}")
            continue
        reasons[idx] = str(item.get("reason", ""))[:300]
        for t in item.get("tags", []) or []:
            label = str(t.get("label", "")).upper()
            if label not in TAG_COLS:
                problems.append(f"idx {idx}: unknown label {label!r}")
                continue
            span = fix_span(call.utterances[idx].text, t.get("span"), t.get("quote"))
            out[idx].append({**t, "label": label, "span": span})
    return out, reasons, problems


def main() -> None:
    """Pre-label one representative call per template and write the review CSV."""
    system, version = read_prompt("prelabel")
    exclude = set() if blind_labels_saved() else blind_call_ids()
    reps = representatives(exclude)
    skipped = sorted(set(json.loads(Path("data/labels/templates.json").read_text(encoding="utf-8")).values()) - set(reps))
    if skipped:
        print(f"blind labels not saved yet: skipped templates {skipped} (only blind calls)")
    calls = {t: load_call(Path(f"data/raw/{cid}.json")) for t, cid in reps.items()}
    reqs = [(system, masked_transcript(c)) for c in calls.values()]
    results = complete_json_many(reqs, prompt_version=version, tag="prelabel")
    rows = []
    for (t, call), res in zip(calls.items(), results):
        if isinstance(res, Exception):
            print(f"{t} {call.call_id}: LLM failed: {res}")
            continue
        tags, reasons, problems = parse_tags(call, res.data)
        if problems:
            print(f"{t} {call.call_id}: dropped {problems}")
        for u in call.utterances:
            row = {"template_id": t, "call_id": call.call_id, "idx": u.idx, "speaker": u.speaker,
                   "stime": u.stime, "text": u.text}
            labels = {x["label"]: x for x in tags.get(u.idx, [])}
            for col in TAG_COLS:
                row[col] = 1 if col in labels else 0
            row["factor"] = next((x.get("factor") for x in labels.values() if x.get("factor")), "")
            row["target"] = next((x.get("target") for x in labels.values() if x.get("target")), "")
            row["generic"] = int(bool(labels.get("SENSITIVE", {}).get("generic")))
            row["llm_confidence"] = ";".join(f"{k}:{v.get('confidence', '')}" for k, v in labels.items())
            row["llm_reason"] = reasons.get(u.idx, "")
            rows.append(row)
    if OUT.exists():
        done = {r["template_id"] for r in rows}
        rows = [r for r in csv.DictReader(open(OUT, encoding="utf-8")) if r["template_id"] not in done] + rows
        rows.sort(key=lambda r: (r["template_id"], int(r["idx"])))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"wrote {OUT}: {len(rows)} utterances from {len(set(r['call_id'] for r in rows))} template representatives")


if __name__ == "__main__":
    main()
