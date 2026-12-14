"""LLM request planner / runner for the evaluation (free tier: ~100 requests/day per model).

Usage::

    python -m src.eval.llm_plan [--phase provided|hard|fixtures120b] [--remaining-20b N] [--remaining-120b N]
    python -m src.eval.llm_plan --execute --phase provided

Without ``--execute`` nothing is sent: the exact request plan is printed (unique requests per phase, which
transcripts share each one, whether it is already cached, NEW requests per model versus remaining quota, the cache
hit rate the evaluation will see). Dry runs never touch the network.

Phases (user decisions, binding):
1. ``provided``: the 100 provided calls, A-LLM (one combined request per call covering both tasks) and B-LLM,
   both on openai/gpt-oss-20b. Identical masked transcripts collapse to one request.
2. ``hard``: data/hard/HARD_*.json, A-LLM + B-LLM on gpt-oss-20b, with the 20b quota left after phase 1 minus a
   reserve of 4. If not everything fits, HARD calls whose themes are all covered by other kept HARD calls are dropped
   (most-redundant first) and reported "LLM not run (rate limit)".
3. ``fixtures120b``: separate experiment, B-LLM on fixtures E16-E36 + E36b with openai/gpt-oss-120b. Never mixed into
   the A vs B tables.

``--execute`` runs one phase sequentially, throttled to ``TPM_LIMIT`` tokens/minute (sliding 60 s window of measured
tokens), stops gracefully on a persistent 429 and appends a manifest to ``reports/llm_runs.csv``.
"""
from __future__ import annotations

import argparse
import csv
import json
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from src.approach_a import llm as a_llm
from src.approach_b.taggers import llm_tagger
from src.config import ROOT
from src.core.types import Call
from src.io.loader import load_call
from src.llm import client
from src.llm.validate import LLMOutputError

M20 = "openai/gpt-oss-20b"
M120 = "openai/gpt-oss-120b"
DAILY_LIMIT = 100
RESERVE_20B = 4
TPM_LIMIT = 8000
EST_OUT_TOKENS = 900  # rough completion estimate (reasoning + JSON) used only for throttling before a request
RAW_DIR = ROOT / "data" / "raw"
HARD_DIR = ROOT / "data" / "hard"
EDGE_DIR = ROOT / "tests" / "fixtures" / "edge"
MANIFEST = ROOT / "reports" / "llm_runs.csv"
MANIFEST_COLS = ["ts", "phase", "system", "model", "transcript_id", "window", "request_hash", "cached", "tokens_in",
                 "tokens_out", "latency_ms", "status"]
NOT_RUN = "not run (rate limit)"
HARD_NOT_RUN = "LLM not run (rate limit)"
FIXTURE_IDS = [f"E{i}" for i in range(16, 37)] + ["E36b"]

BUILDERS: dict[str, Callable[[Call], list[tuple[str, str, str]]]] = {
    "A-LLM": a_llm.build_requests,
    "B-LLM": llm_tagger.build_requests,
}
LOG_TAG = {"A-LLM": "a_llm_combined", "B-LLM": "b_llm_tagger"}


@dataclass
class Req:
    """One unique request (cache key) and every (transcript, window) that maps to it."""

    phase: str
    system: str
    model: str
    version: str
    sys_prompt: str
    user: str
    key: str
    cached: bool
    users: list[tuple[str, int]] = field(default_factory=list)  # (transcript_id, window)

    @property
    def est_tokens_in(self) -> int:
        return (len(self.sys_prompt) + len(self.user)) // 4


@dataclass
class Phase:
    name: str
    model: str
    systems: list[str]
    calls: dict[str, Call]
    reqs: list[Req]
    load_errors: dict[str, str] = field(default_factory=dict)
    dropped: dict[str, str] = field(default_factory=dict)  # transcript_id -> reason
    budget: Optional[int] = None

    def new_reqs(self, exclude: set[str] | None = None) -> list[Req]:
        ex = exclude or set()
        return [r for r in self.reqs if not r.cached and r.key not in ex
                and any(t not in self.dropped for t, _ in r.users)]


# --------------------------------------------------------------------------- building the plan

def _load_dir(paths: list[Path]) -> tuple[dict[str, Call], dict[str, str]]:
    calls, errors = {}, {}
    for p in paths:
        try:
            calls[p.stem] = load_call(p)
        except Exception as e:  # noqa: BLE001  (malformed fixtures are expected)
            errors[p.stem] = f"{type(e).__name__}: {e}"[:120]
    return calls, errors


def _collect(phase: str, model: str, systems: list[str], calls: dict[str, Call],
             seen: dict[str, Req] | None = None) -> list[Req]:
    """Unique requests in first-seen order; ``seen`` lets later phases see keys planned earlier."""
    out: dict[str, Req] = {}
    for system in systems:
        for cid, call in calls.items():
            for w, (s, u, v) in enumerate(BUILDERS[system](call)):
                key = client.request_key(s, u, v, model)
                if key not in out:
                    out[key] = Req(phase, system, model, v, s, u, key, client.cache.get(key) is not None)
                out[key].users.append((cid, w))
    return list(out.values())


def build_provided() -> Phase:
    calls, errors = _load_dir(sorted(RAW_DIR.glob("*.json")))
    return Phase("provided", M20, ["A-LLM", "B-LLM"], calls, _collect("provided", M20, ["A-LLM", "B-LLM"], calls),
                 errors)


def hard_themes() -> dict[str, list[str]]:
    with open(HARD_DIR / "labels.csv", encoding="utf-8") as fh:
        return {r["call_id"]: [t.strip() for t in r["theme"].split(";") if t.strip()] for r in csv.DictReader(fh)}


def build_hard(budget: int, already: set[str]) -> Phase:
    themes = hard_themes()
    calls, errors = _load_dir([HARD_DIR / f"{c}.json" for c in themes])
    ph = Phase("hard", M20, ["A-LLM", "B-LLM"], calls, _collect("hard", M20, ["A-LLM", "B-LLM"], calls), errors,
               budget=budget)
    apply_hard_drop(ph, themes, budget, already)
    return ph


def _cost(ph: Phase, cid: str, already: set[str]) -> int:
    """New requests attributable only to this transcript (a shared request is free if another kept call uses it)."""
    n = 0
    for r in ph.reqs:
        if r.cached or r.key in already or cid not in {t for t, _ in r.users}:
            continue
        if all(t == cid or t in ph.dropped for t, _ in r.users):
            n += 1
    return n


def apply_hard_drop(ph: Phase, themes: dict[str, list[str]], budget: int, already: set[str]) -> None:
    """Drop HARD calls until the new requests fit ``budget``.

    Rule: a call is droppable only if every one of its themes is still covered by another kept call. Among droppable
    calls drop the most redundant one (largest min-coverage of its themes by other kept calls; ties -> highest id).
    If nothing is droppable and it still does not fit, drop by highest id (reason says so).
    """
    while len(ph.new_reqs(already)) > budget:
        kept = [c for c in themes if c in ph.calls and c not in ph.dropped and _cost(ph, c, already) > 0]
        if not kept:
            break
        cov = Counter(t for c in themes if c not in ph.dropped for t in themes[c])
        cands = []
        for c in kept:
            others = [cov[t] - 1 for t in themes[c]]
            if others and min(others) >= 1:
                cands.append((min(others), c))
        if cands:
            redund, c = max(cands)
            covered = ", ".join(f"{t} (still in {cov[t] - 1} other kept)" for t in themes[c])
            ph.dropped[c] = f"themes duplicated by other HARD calls: {covered}"
        else:
            c = max(kept)
            ph.dropped[c] = "budget exhausted; no theme-duplicated call left (unique themes lost)"


# --------------------------------------------------------------------------- quota

def remaining_quota(model: str, override: Optional[int]) -> tuple[int, str]:
    """Remaining daily requests for ``model`` and the stated assumption behind the number."""
    if override is not None:
        return override, "from command-line override"
    rl = client.latest_ratelimit().get(model, {})
    if rl.get("x-ratelimit-remaining-requests") not in (None, ""):
        age = (time.time() - float(rl.get("ts", 0))) / 60
        return int(float(rl["x-ratelimit-remaining-requests"])), (
            f"from the latest x-ratelimit-remaining-requests header ({age:.0f} min old; assumes no other use since "
            "and no daily reset in between)")
    used = 0
    day = time.strftime("%Y-%m-%d", time.gmtime())
    log = ROOT / client.LOG_PATH
    if log.exists():
        for line in log.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("model") == model and not r.get("cached") and \
                    time.strftime("%Y-%m-%d", time.gmtime(r.get("ts", 0))) == day:
                used += 1 + int(r.get("retries", 0) or 0)
    return max(DAILY_LIMIT - used, 0), (
        f"no rate-limit header saved; estimated as {DAILY_LIMIT} - {used} uncached requests (incl. retries) logged "
        f"today (UTC) for this model")


# --------------------------------------------------------------------------- printing

def _eval_lookups(ph: Phase) -> int:
    """Cache lookups the evaluation will make: each system x 2 tasks x windows per non-dropped transcript."""
    return sum(2 for r in ph.reqs for t, _ in r.users if t not in ph.dropped)


def print_phase(ph: Phase, remaining: int, assumption: str, budget: int, already: set[str]) -> None:
    print(f"\n=== Phase {ph.name}: model {ph.model}, systems {', '.join(ph.systems)} ===")
    if ph.load_errors:
        print(f"  load errors (not sent): {ph.load_errors}")
    pairs = sum(len(BUILDERS[s](c)) for s in ph.systems for c in ph.calls.values())
    print(f"  transcripts: {len(ph.calls)}; (transcript, system, window) pairs: {pairs}; "
          f"unique requests: {len(ph.reqs)} (collapse {pairs} -> {len(ph.reqs)})")
    print(f"  {'system':6} {'prompt_version':18} {'key':16} {'cached':6} {'~tok_in':>7}  transcripts sharing it")
    for r in ph.reqs:
        ids = [f"{t}#w{w}" if w else t for t, w in r.users]
        drop = all(t in ph.dropped for t, _ in r.users)
        flag = "yes" if r.cached else ("DROP" if drop else "no")
        shown = ", ".join(ids[:8]) + (f", ... (+{len(ids) - 8})" if len(ids) > 8 else "")
        print(f"  {r.system:6} {r.version:18} {r.key[:16]} {flag:6} {r.est_tokens_in:>7}  {shown}")
    if ph.dropped:
        print(f"  dropped ({len(ph.dropped)}) -> status '{HARD_NOT_RUN}':")
        for c, why in sorted(ph.dropped.items()):
            print(f"    {c}: {why}")
    new = ph.new_reqs(already)
    by_sys = Counter(r.system for r in new)
    lookups = _eval_lookups(ph)
    hit = (lookups - len(new)) / lookups if lookups else 0.0
    print(f"  NEW requests: {len(new)} ({dict(by_sys)}) on {ph.model}; ~input tokens {sum(r.est_tokens_in for r in new)}")
    print(f"  remaining {ph.model}: {remaining} ({assumption}); budget for this phase: {budget}"
          + (" -> FITS" if len(new) <= budget else " -> DOES NOT FIT"))
    print(f"  evaluation cache lookups (2 tasks x systems x windows): {lookups}; cache hit rate after this phase "
          f"runs: {hit:.3f} ({lookups - len(new)}/{lookups})")


def plan(args: argparse.Namespace) -> dict[str, tuple[Phase, int]]:
    """Build (and print) the plan for the requested phases. Never sends a request."""
    rem20, as20 = remaining_quota(M20, args.remaining_20b)
    rem120, as120 = remaining_quota(M120, args.remaining_120b)
    out: dict[str, tuple[Phase, int]] = {}
    want = [args.phase] if args.phase else ["provided", "hard", "fixtures120b"]
    prov = build_provided()
    prov_new = prov.new_reqs()
    if "provided" in want:
        b = max(rem20 - RESERVE_20B, 0)
        print_phase(prov, rem20, as20 + f"; minus reserve {RESERVE_20B}", b, set())
        out["provided"] = (prov, b)
    if "hard" in want:
        already = {r.key for r in prov.reqs}
        b = max(rem20 - len(prov_new) - RESERVE_20B, 0)
        hard = build_hard(b, already)
        print_phase(hard, rem20, as20 + f"; minus {len(prov_new)} for phase provided, minus reserve {RESERVE_20B}",
                    b, already)
        out["hard"] = (hard, b)
    if "fixtures120b" in want:
        calls, errors = _load_dir([EDGE_DIR / f"{i}.json" for i in FIXTURE_IDS])
        fx = Phase("fixtures120b", M120, ["B-LLM"], calls, _collect("fixtures120b", M120, ["B-LLM"], calls), errors)
        print("\n(separate experiment, clearly labelled; never mixed into the A vs B tables)")
        print_phase(fx, rem120, as120, rem120, set())
        out["fixtures120b"] = (fx, rem120)
    print("\nAll other LLM fixture cells (A-LLM on fixtures, 20b fixtures, cascade): "
          f"'{NOT_RUN}'. The cascade reuses cached B-LLM responses (cache_only=True), no new requests.")
    return out


# --------------------------------------------------------------------------- execution

def _write_manifest(rows: list[dict[str, Any]]) -> None:
    MANIFEST.parent.mkdir(parents=True, exist_ok=True)
    new = not MANIFEST.exists()
    with open(MANIFEST, "a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=MANIFEST_COLS)
        if new:
            w.writeheader()
        w.writerows(rows)


def execute(ph: Phase, budget: int, already: set[str], sleep: Callable[[float], None] = time.sleep) -> list[dict]:
    """Run the phase's new requests sequentially under the budget and the TPM limit; write the manifest."""
    client.MAX_RETRIES_429 = 3
    history: list[tuple[float, int]] = []  # (time, tokens) of real requests in this run
    rows: list[dict[str, Any]] = []
    sent, stopped = 0, None
    ts = time.time()

    def row(r: Req, t: str, w: int, cached: bool, resp: Any, status: str) -> dict[str, Any]:
        return {"ts": round(ts, 1), "phase": ph.name, "system": r.system, "model": r.model, "transcript_id": t,
                "window": w, "request_hash": r.key[:16], "cached": cached,
                "tokens_in": getattr(resp, "tokens_in", ""), "tokens_out": getattr(resp, "tokens_out", ""),
                "latency_ms": round(getattr(resp, "latency_ms", 0.0), 1) if resp is not None else "",
                "status": status}

    for r in ph.reqs:
        live = [(t, w) for t, w in r.users if t not in ph.dropped]
        for t, w in r.users:
            if t in ph.dropped:
                rows.append(row(r, t, w, False, None, HARD_NOT_RUN))
        if not live:
            continue
        if r.cached or r.key in already:
            resp = None
            try:
                resp = client.complete_json(r.sys_prompt, r.user, r.version, model=r.model, tag=LOG_TAG[r.system],
                                            item_id=live[0][0], cache_only=True)
            except Exception:  # noqa: BLE001
                pass
            rows += [row(r, t, w, True, resp, "ok (cache)") for t, w in live]
            continue
        if stopped or sent >= budget:
            rows += [row(r, t, w, False, None, NOT_RUN) for t, w in live]
            stopped = stopped or "budget reached"
            continue
        est = r.est_tokens_in + EST_OUT_TOKENS
        while True:  # sliding 60 s token window
            now = time.time()
            history[:] = [(x, n) for x, n in history if now - x < 60]
            if not history or sum(n for _, n in history) + est <= TPM_LIMIT:
                break
            sleep(max(60 - (now - history[0][0]), 0.5))
        try:
            resp = client.complete_json(r.sys_prompt, r.user, r.version, model=r.model, tag=LOG_TAG[r.system],
                                        item_id=live[0][0])
            sent += 0 if resp.cached else 1
            history.append((time.time(), resp.tokens_in + resp.tokens_out))
            rows += [row(r, t, w, i > 0 or resp.cached, resp, "ok" if i == 0 else "ok (shared prompt)")
                     for i, (t, w) in enumerate(live)]
        except client.LLMUnavailable as e:
            stopped = f"provider unavailable / persistent 429: {e}"
            rows += [row(r, t, w, False, None, NOT_RUN) for t, w in live]
        except LLMOutputError as e:
            sent += 1
            rows += [row(r, t, w, False, None, f"error (invalid JSON: {str(e)[:60]})") for t, w in live]
    _write_manifest(rows)
    st = Counter(x["status"] for x in rows)
    print(f"\nExecuted phase {ph.name}: {sent} new request(s); statuses {dict(st)}"
          + (f"; stopped: {stopped}" if stopped else ""))
    print(f"Manifest appended: {MANIFEST}")
    return rows


def main(argv: Optional[list[str]] = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--execute", action="store_true", help="send the requests of ONE phase (default: dry run)")
    ap.add_argument("--phase", choices=["provided", "hard", "fixtures120b"])
    ap.add_argument("--remaining-20b", type=int, default=None)
    ap.add_argument("--remaining-120b", type=int, default=None)
    args = ap.parse_args(argv)
    if args.execute and not args.phase:
        ap.error("--execute needs --phase (one phase at a time)")
    plans = plan(args)
    if not args.execute:
        print("\nDRY RUN: no request was sent.")
        return
    ph, budget = plans[args.phase]
    already: set[str] = set()
    if args.phase == "hard":
        already = {r.key for r in build_provided().reqs}
    execute(ph, budget, already)


if __name__ == "__main__":
    main()
