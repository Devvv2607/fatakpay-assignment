"""Rendering and execution helpers for the Streamlit app.

Everything here renders a :class:`src.core.types.DetectionResult`; nothing depends on how a system works inside.
Systems are always called through ``src.systems.run`` (module attribute, so tests can monkeypatch it).
"""
from __future__ import annotations

import html
import io
import json
import traceback
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import src.systems as systems
from src.core.types import Call, DetectionResult, Evidence

ROOT = Path(__file__).resolve().parents[1]

TASKS = {"Profanity Detection": "profanity", "Privacy & Compliance Violation": "compliance"}
APPROACHES = {"A (baseline)": "A", "B (ours)": "B"}
METHODS = {"Rule-Based (Regex)": "regex", "Machine Learning": "ml", "LLM": "llm", "Cascade": "cascade"}
LLM_MSG = "LLM unavailable: set GROQ_API_KEY in .env or Streamlit secrets."

STATE_COLORS = {"UNVERIFIED": "#e8b4b0", "VERIFYING": "#f2d49b", "VERIFIED": "#a9d3b0"}

SAMPLE_RAW = ["CALL_0001", "CALL_0002", "CALL_0004", "CALL_0010", "CALL_0062", "CALL_0092"]
SAMPLE_EDGE = ["E09", "E12b", "E16", "E18", "E22", "E28", "E30", "E35", "E36b"]


# --------------------------------------------------------------------------------------------- samples
def sample_catalog() -> dict[str, Path]:
    """Display label -> path for the sample selectbox (only files that exist)."""
    out: dict[str, Path] = {}
    for cid in SAMPLE_RAW:
        p = ROOT / "data" / "raw" / f"{cid}.json"
        if p.exists():
            out[f"Dataset: {cid}"] = p
    descs: dict[str, Any] = {}
    exp = ROOT / "tests" / "fixtures" / "edge" / "expected.json"
    if exp.exists():
        try:
            descs = json.loads(exp.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            descs = {}
    for eid in SAMPLE_EDGE:
        p = ROOT / "tests" / "fixtures" / "edge" / f"{eid}.json"
        if p.exists():
            d = str(descs.get(eid, {}).get("description", "")).rstrip(".")
            label = f"Edge case {eid}" + (f": {d}" if d else "")
            out[label[:110]] = p
    hard = ROOT / "data" / "hard"
    if hard.is_dir():
        for p in sorted(hard.glob("*.json")):
            out[f"Hard set: {p.stem}"] = p
    return out


# --------------------------------------------------------------------------------------------- running
@dataclass
class RunOutcome:
    """Result of one guarded system run: either ``result`` or a user-facing ``error``."""

    result: Optional[DetectionResult] = None
    error: str = ""
    kind: str = ""  # "" | unavailable | llm | error
    detail: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


def _is_llm_unavailable(exc: BaseException) -> bool:
    try:
        from src.llm.client import LLMUnavailable  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return type(exc).__name__ == "LLMUnavailable"
    return isinstance(exc, LLMUnavailable)


def llm_key_present() -> bool:
    """True if a Groq key is configured; never raises."""
    try:
        from src.llm.client import llm_available  # noqa: PLC0415

        return bool(llm_available())
    except Exception:  # noqa: BLE001
        return False


def safe_run(call: Call, task: str, approach: str, method: str) -> RunOutcome:
    """Run one system; translate every failure into a message instead of raising."""
    try:
        res = systems.run(call, task, approach, method)  # type: ignore[arg-type]
        if not isinstance(res, DetectionResult):
            return RunOutcome(error="System returned an unexpected object.", kind="error", detail=repr(res)[:500])
        return RunOutcome(result=res)
    except (ImportError, ModuleNotFoundError) as e:
        return RunOutcome(error=f"Method not available yet ({approach}-{method}): {e}", kind="unavailable",
                          detail=traceback.format_exc())
    except Exception as e:  # noqa: BLE001
        if _is_llm_unavailable(e):
            return RunOutcome(error=LLM_MSG, kind="llm", detail=str(e))
        return RunOutcome(error=f"{type(e).__name__}: {e}", kind="error", detail=traceback.format_exc())


# --------------------------------------------------------------------------------------------- formatting
def fmt_time(t: Optional[float]) -> str:
    """Seconds -> mm:ss (same format as the decide layer)."""
    if t is None:
        return "--:--"
    try:
        from src.approach_b.decide import fmt_time as _ft  # noqa: PLC0415

        return _ft(float(t))
    except Exception:  # noqa: BLE001
        t = float(t)
        return f"{int(t // 60):02d}:{int(t % 60):02d}"


def badge(present: bool, label_yes: str = "Present", label_no: str = "Not Present") -> str:
    """Small coloured pill (HTML)."""
    if present:
        return f'<span class="fp-badge fp-yes">{label_yes}</span>'
    return f'<span class="fp-badge fp-no">{label_no}</span>'


def fmt_conf(res: DetectionResult) -> str:
    if res.confidence is None:
        return "n/a"
    t = f" ({res.confidence_type})" if res.confidence_type else ""
    return f"{res.confidence:.3f}{t}"


def _esc(text: str) -> str:
    """HTML-escape, and neutralise characters Streamlit markdown would interpret ($ math, * _ emphasis)."""
    return (html.escape(text).replace("$", "&#36;").replace("*", "&#42;").replace("_", "&#95;")
            .replace("`", "&#96;").replace("~", "&#126;"))


def _highlight(text: str, span: Optional[tuple[int, int]]) -> str:
    """Escape text and wrap the character span in <mark>."""
    if not span:
        return _esc(text)
    s, e = max(0, int(span[0])), min(len(text), int(span[1]))
    if s >= e:
        return _esc(text)
    return (_esc(text[:s]) + '<mark class="fp-span">' + _esc(text[s:e]) + "</mark>"
            + _esc(text[e:]))


def evidence_html(evs: list[Evidence]) -> str:
    """Evidence lines as an HTML list."""
    if not evs:
        return '<div class="fp-muted">No evidence lines.</div>'
    rows = []
    for ev in evs:
        tags = " ".join(f'<span class="fp-tag">{html.escape(t)}</span>' for t in ev.tags)
        reason = f'<div class="fp-muted">{_esc(ev.reason)}</div>' if ev.reason else ""
        rows.append(
            f'<div class="fp-ev"><span class="fp-time">[{fmt_time(ev.stime)}] line {ev.idx}</span> '
            f'<b>{_esc(ev.speaker)}:</b> {_highlight(ev.text, ev.span)} {tags}{reason}</div>')
    return "".join(rows)


def transcript_html(call: Call, res: Optional[DetectionResult]) -> str:
    """Full transcript; evidence lines highlighted, spans marked. All text escaped."""
    by_idx: dict[int, list[Evidence]] = {}
    if res is not None:
        for ev in res.evidence:
            by_idx.setdefault(ev.idx, []).append(ev)
    rows = []
    for u in call.utterances:
        evs = by_idx.get(u.idx, [])
        span = next((ev.span for ev in evs if ev.span), None)
        cls = "fp-line fp-hit" if evs else "fp-line"
        spk_cls = {"Agent": "fp-agent", "Customer": "fp-cust"}.get(u.speaker, "fp-unk")
        raw = f' <span class="fp-muted">({html.escape(u.raw_speaker)})</span>' \
            if u.raw_speaker and u.raw_speaker != u.speaker else ""
        tags = "".join(f'<span class="fp-tag">{html.escape(t)}</span>' for ev in evs for t in ev.tags)
        rows.append(
            f'<div class="{cls}"><span class="fp-time">{u.idx:>3} [{fmt_time(u.stime)}]</span>'
            f'<span class="fp-spk {spk_cls}">{html.escape(u.speaker)}</span>{raw} '
            f'<span>{_highlight(u.text, span)}</span> {tags}</div>')
    if not rows:
        return '<div class="fp-muted">No usable utterances.</div>'
    return '<div class="fp-transcript">' + "".join(rows) + "</div>"


def timeline_html(call: Call, res: DetectionResult) -> str:
    """Horizontal strip of verification states over call time with markers at evidence lines."""
    trace = sorted(res.state_trace, key=lambda s: (s.stime, s.idx))
    starts = [u.stime for u in call.utterances] or [0.0]
    ends = [u.etime for u in call.utterances] or [0.0]
    t0 = min(starts + [s.stime for s in trace]) if trace else min(starts)
    t1 = max(ends + starts + [s.stime for s in trace] + [e.etime for e in res.evidence])
    if t1 <= t0:
        t1 = t0 + 1.0
    span = t1 - t0

    def pct(t: float) -> float:
        return max(0.0, min(100.0, (t - t0) / span * 100))

    segs = []
    if not trace:
        segs.append(f'<div class="fp-seg" style="left:0;width:100%;background:{STATE_COLORS["UNVERIFIED"]}" '
                    f'title="UNVERIFIED (no state trace)"></div>')
    else:
        if trace[0].stime > t0:
            segs.append(f'<div class="fp-seg" style="left:0;width:{pct(trace[0].stime):.2f}%;'
                        f'background:{STATE_COLORS["UNVERIFIED"]}" title="UNVERIFIED"></div>')
        for i, st in enumerate(trace):
            a = pct(st.stime)
            b = pct(trace[i + 1].stime) if i + 1 < len(trace) else 100.0
            color = STATE_COLORS.get(st.state, "#d0d0d0")
            title = html.escape(f"{st.state} from {fmt_time(st.stime)}: {st.event}", quote=True)
            segs.append(f'<div class="fp-seg" style="left:{a:.2f}%;width:{max(b - a, 0.3):.2f}%;'
                        f'background:{color}" title="{title}"></div>')
    marks = []
    for ev in res.evidence:
        title = html.escape(f"line {ev.idx} at {fmt_time(ev.stime)}: {ev.text[:80]}", quote=True)
        marks.append(f'<div class="fp-mark" style="left:{pct(ev.stime):.2f}%" title="{title}"></div>')
    legend = " ".join(
        f'<span class="fp-leg"><span class="fp-sw" style="background:{c}"></span>{s}</span>'
        for s, c in STATE_COLORS.items())
    legend += ' <span class="fp-leg"><span class="fp-sw" style="background:#7a1f1f;width:3px"></span>evidence line</span>'
    return (f'<div class="fp-tl">{"".join(segs)}{"".join(marks)}</div>'
            f'<div class="fp-tlax"><span>{fmt_time(t0)}</span><span>{fmt_time(t1)}</span></div>'
            f'<div class="fp-legend">{legend}</div>')


def trace_rows(res: DetectionResult) -> list[dict[str, Any]]:
    return [{"line": s.idx, "time": fmt_time(s.stime), "state": s.state, "event": s.event} for s in res.state_trace]


def speaker_row(res: DetectionResult, spk: str) -> dict[str, Any]:
    """Per-speaker profanity summary, tolerant of what keys a module fills in."""
    info = res.per_speaker.get(spk) or res.per_speaker.get(spk.lower()) or {}
    present = info.get("present")
    if present is None:
        present = spk in res.speakers
    conf = info.get("confidence")
    return {
        "present": bool(present),
        "severity": info.get("severity") or (res.severity if present and len(res.speakers) <= 1 else None),
        "target": info.get("target") or (res.target if present and len(res.speakers) <= 1 else None),
        "confidence": conf,
    }


# --------------------------------------------------------------------------------------------- tables
def compare_rows(call: Call, task: str, key_present: bool) -> list[dict[str, Any]]:
    """Run all 7 systems on one call; one row each, errors as notes."""
    rows = []
    for name, (appr, meth) in systems.SYSTEMS.items():
        row: dict[str, Any] = {"system": name, "present": None, "speakers": "", "confidence": None,
                               "confidence_type": "", "latency_ms": None, "cost_usd": None, "note": ""}
        if name in systems.LLM_SYSTEMS and not key_present:
            row["note"] = LLM_MSG
            rows.append(row)
            continue
        out = safe_run(call, task, appr, meth)
        if out.result is None:
            row["note"] = out.error
        else:
            r = out.result
            row.update(present="Present" if r.present else "Not Present", speakers=", ".join(r.speakers),
                       confidence=None if r.confidence is None else round(r.confidence, 3),
                       confidence_type=r.confidence_type, latency_ms=round(r.latency_ms, 1),
                       cost_usd=round(r.cost_usd, 6),
                       note=("degraded: LLM fallback used. " if r.degraded else "") + (r.reason or "")[:160])
        rows.append(row)
    return rows


def batch_from_zip(data: bytes, task: str, approach: str, method: str, max_files: int = 500
                   ) -> tuple[list[dict[str, Any]], list[str]]:
    """Run one system on every JSON in a ZIP. Returns (rows, problems)."""
    from src.io.loader import CallLoadError, load_call  # noqa: PLC0415

    rows: list[dict[str, Any]] = []
    problems: list[str] = []
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return [], ["Not a valid ZIP file."]
    names = [n for n in zf.namelist() if n.lower().endswith(".json") and not n.startswith("__MACOSX")
             and not n.endswith("/")]
    if not names:
        return [], ["The ZIP contains no .json files."]
    if len(names) > max_files:
        problems.append(f"Only the first {max_files} of {len(names)} files were processed.")
        names = names[:max_files]
    for n in sorted(names):
        cid = Path(n).stem
        row: dict[str, Any] = {"call_id": cid, "task": task, "system": f"{approach}-{method}", "present": None,
                               "speakers": "", "confidence": None, "confidence_type": "", "degraded": None,
                               "latency_ms": None, "cost_usd": None, "warnings": 0, "error": ""}
        try:
            info = zf.getinfo(n)
            if info.file_size > 5 * 1024 * 1024:
                raise CallLoadError("file larger than 5 MB")
            call = load_call(zf.read(n), call_id=cid)
        except CallLoadError as e:
            row["error"] = f"load error: {e}"
            rows.append(row)
            continue
        except Exception as e:  # noqa: BLE001
            row["error"] = f"load error: {type(e).__name__}: {e}"
            rows.append(row)
            continue
        out = safe_run(call, task, approach, method)
        row["warnings"] = len(call.warnings)
        if out.result is None:
            row["error"] = out.error
        else:
            r = out.result
            row.update(present=int(r.present), speakers="|".join(r.speakers),
                       confidence=None if r.confidence is None else round(r.confidence, 4),
                       confidence_type=r.confidence_type, degraded=int(r.degraded),
                       latency_ms=round(r.latency_ms, 1), cost_usd=round(r.cost_usd, 6))
        rows.append(row)
    return rows, problems


CSS = """
<style>
.fp-header h1 {margin-bottom: 0.1rem;}
.fp-sub {color:#5b6270; margin-bottom: 0.6rem;}
.fp-badge {display:inline-block; padding:2px 10px; border-radius:10px; font-size:0.85rem; font-weight:600;}
.fp-yes {background:#f4d6d3; color:#7a1f1f; border:1px solid #d9a19b;}
.fp-no {background:#dcebdf; color:#1f5130; border:1px solid #a9cdb2;}
.fp-muted {color:#6b7280; font-size:0.85rem;}
.fp-tag {display:inline-block; background:#eef0f3; color:#374151; border-radius:4px; padding:0 5px;
         margin-left:3px; font-size:0.72rem; font-family:monospace;}
.fp-time {color:#6b7280; font-family:monospace; font-size:0.8rem; margin-right:6px; white-space:pre;}
.fp-ev {padding:6px 8px; border-left:3px solid #b45309; background:#fbf7ef; margin:4px 0; border-radius:3px;}
.fp-span {background:#f6d58e; padding:0 2px; border-radius:2px;}
.fp-transcript {border:1px solid #e5e7eb; border-radius:6px; padding:6px; max-height:520px; overflow-y:auto;}
.fp-line {padding:3px 6px; border-radius:3px; line-height:1.45;}
.fp-hit {background:#fbf1dc; border-left:3px solid #b45309;}
.fp-spk {display:inline-block; min-width:72px; font-weight:600; font-size:0.85rem;}
.fp-agent {color:#1e3a8a;} .fp-cust {color:#065f46;} .fp-unk {color:#6b7280;}
.fp-tl {position:relative; height:26px; border-radius:4px; overflow:hidden; border:1px solid #d1d5db; margin-top:4px;}
.fp-seg {position:absolute; top:0; height:100%;}
.fp-mark {position:absolute; top:0; height:100%; width:3px; background:#7a1f1f; margin-left:-1px;}
.fp-tlax {display:flex; justify-content:space-between; font-family:monospace; font-size:0.75rem; color:#6b7280;}
.fp-legend {font-size:0.78rem; color:#4b5563; margin-bottom:6px;}
.fp-leg {margin-right:12px; white-space:nowrap;}
.fp-sw {display:inline-block; width:12px; height:10px; margin-right:4px; vertical-align:middle; border:1px solid #c4c4c4;}
</style>
"""
