"""Assign every call to a template (call skeleton) for grouped splits and grouped review files."""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from src.eval.eda import load_calls, skeleton

OUT = Path("data/labels/templates.json")


def assign_templates() -> dict[str, str]:
    """Return {call_id: template_id}; template ids T01.. ordered by cluster size, then first call id."""
    calls = load_calls()
    groups: dict[tuple, list[str]] = defaultdict(list)
    for cid, c in calls.items():
        groups[tuple(f"{u['speaker']}: {skeleton(u['text'])}" for u in c)].append(cid)
    ordered = sorted(groups.values(), key=lambda ids: (-len(ids), ids[0]))
    return {cid: f"T{k:02d}" for k, ids in enumerate(ordered, 1) for cid in ids}


def main() -> None:
    """Write data/labels/templates.json."""
    m = assign_templates()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(m, indent=1, sort_keys=True), encoding="utf-8")
    print(f"wrote {OUT}: {len(m)} calls, {len(set(m.values()))} templates")


if __name__ == "__main__":
    main()
