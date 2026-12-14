"""Streamlit app: loan-collection call analysis (profanity and privacy/compliance), 7 systems.

Run from the repo root:  streamlit run app/streamlit_app.py
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from app import components as C  # noqa: E402
from src.core.types import Call, DetectionResult  # noqa: E402

REPO_URL = "https://github.com/Devvv2607/fatakpay-assignment"

st.set_page_config(page_title="Collection Call Analysis", layout="wide")
st.markdown(C.CSS, unsafe_allow_html=True)


# ----------------------------------------------------------------------------------------------- cached
@st.cache_data(show_spinner=False)
def max_upload_mb() -> float:
    try:
        from src.config import settings  # noqa: PLC0415

        return float(settings().get("app", {}).get("max_upload_mb", 5))
    except Exception:  # noqa: BLE001
        return 5.0


@st.cache_data(show_spinner=False)
def samples() -> dict[str, str]:
    return {k: str(v) for k, v in C.sample_catalog().items()}


@st.cache_data(show_spinner=False, max_entries=64)
def parse_call(data: bytes, call_id: str) -> tuple[Call | None, str]:
    """Load a call from bytes; returns (call, error message)."""
    from src.io.loader import CallLoadError, load_call  # noqa: PLC0415

    try:
        return load_call(data, call_id=call_id), ""
    except CallLoadError as e:
        return None, str(e)
    except Exception as e:  # noqa: BLE001
        return None, f"Could not read this call ({type(e).__name__}): {e}"


@st.cache_resource(show_spinner=False)
def key_present() -> bool:
    return C.llm_key_present()


# ----------------------------------------------------------------------------------------------- header
st.markdown(
    '<div class="fp-header"><h1>Collection Call Analysis</h1>'
    '<div class="fp-sub">Detects profanity by agent and customer, and disclosure of customer financial details '
    f'before identity verification. Seven systems: approaches A and B, each with regex, ML and LLM. '
    f'<a href="{REPO_URL}" target="_blank">Source and report</a></div></div>',
    unsafe_allow_html=True)

# ----------------------------------------------------------------------------------------------- sidebar
with st.sidebar:
    st.header("Settings")
    task_label = st.radio("Task", list(C.TASKS), key="task")
    appr_label = st.radio("Approach", list(C.APPROACHES), key="approach")
    approach = C.APPROACHES[appr_label]
    method_opts = [m for m in C.METHODS if approach == "B" or m != "Cascade"]
    method_label = st.radio("Method", method_opts, key="method")
    task, method = C.TASKS[task_label], C.METHODS[method_label]
    has_key = key_present()
    if method == "llm" and not has_key:
        st.info(C.LLM_MSG)
    elif method == "cascade" and not has_key:
        st.caption("No LLM key: the cascade will run regex and ML only and mark the result degraded.")
    st.divider()
    st.subheader("Sample calls")
    sample_map = samples()
    sample_label = st.selectbox("Try a sample without uploading", ["(none)"] + list(sample_map), key="sample")
    st.caption("Uploading a file overrides the sample.")


# ----------------------------------------------------------------------------------------------- input
def current_call() -> tuple[Call | None, str]:
    """Return the call to analyse (upload wins over sample) or an error message."""
    up = st.session_state.get("upload")
    limit = max_upload_mb()
    if up is not None:
        name = getattr(up, "name", "uploaded.json")
        if not name.lower().endswith(".json"):
            return None, f"Wrong file type: '{name}'. Upload a .json transcript."
        data = up.getvalue()
        if len(data) > limit * 1024 * 1024:
            return None, f"File is {len(data) / 1e6:.1f} MB; the limit is {limit:g} MB."
        return parse_call(data, Path(name).stem or "uploaded")
    if sample_label != "(none)" and sample_label in sample_map:
        p = Path(sample_map[sample_label])
        try:
            return parse_call(p.read_bytes(), p.stem)
        except OSError as e:
            return None, f"Could not read sample: {e}"
    return None, ""


def show_outcome(call: Call, out: C.RunOutcome) -> None:
    if out.result is None:
        if out.kind == "llm":
            st.warning(out.error)
        elif out.kind == "unavailable":
            st.info(out.error)
        else:
            st.error(f"The system failed on this call. {out.error}")
        if out.detail:
            with st.expander("Details"):
                st.code(out.detail)
        st.subheader("Transcript")
        st.markdown(C.transcript_html(call, None), unsafe_allow_html=True)
        return
    render_result(call, out.result)


def render_profanity(res: DetectionResult) -> None:
    st.markdown(f"**Profanity in call:** {C.badge(res.present)}", unsafe_allow_html=True)
    for spk in ("Agent", "Customer"):
        row = C.speaker_row(res, spk)
        with st.container(border=True):
            c1, c2, c3, c4 = st.columns([1.2, 1, 1, 1])
            c1.markdown(f"**{spk}** &nbsp; {C.badge(row['present'])}", unsafe_allow_html=True)
            c2.markdown(f"Severity: {row['severity'] or '-'}")
            c3.markdown(f"Target: {row['target'] or '-'}")
            conf = row["confidence"]
            c4.markdown(f"Confidence: {conf:.3f}" if isinstance(conf, (int, float)) else "Confidence: -")
            evs = [e for e in res.evidence if e.speaker == spk]
            if evs:
                st.markdown(C.evidence_html(evs), unsafe_allow_html=True)
    other = [e for e in res.evidence if e.speaker not in ("Agent", "Customer")]
    if other:
        st.markdown("Other evidence (speaker unknown):")
        st.markdown(C.evidence_html(other), unsafe_allow_html=True)
    if res.reason:
        st.caption(res.reason)


def render_compliance(call: Call, res: DetectionResult) -> None:
    st.markdown(f"**Privacy / compliance violation:** {C.badge(res.present)}", unsafe_allow_html=True)
    if res.present:
        st.markdown("**Violating line(s)**")
        st.markdown(C.evidence_html(res.evidence), unsafe_allow_html=True)
        if res.reason:
            st.caption(res.reason)
    else:
        st.markdown(f"**Reason:** {res.reason or 'No reason given by this system.'}")
    st.markdown("**Verification timeline**")
    st.markdown(C.timeline_html(call, res), unsafe_allow_html=True)
    if res.state_trace:
        with st.expander("State trace"):
            st.dataframe(pd.DataFrame(C.trace_rows(res)), hide_index=True, width="stretch")
    else:
        st.caption("This system does not produce a state trace; the strip shows evidence positions only.")
    if not res.present and res.evidence:
        with st.expander("Lines considered"):
            st.markdown(C.evidence_html(res.evidence), unsafe_allow_html=True)


def render_result(call: Call, res: DetectionResult) -> None:
    if res.degraded:
        st.warning("Degraded: the LLM step was unavailable, so this result used the fallback (regex and ML only).")
    extra = [w for w in res.warnings if w not in call.warnings]
    for w in extra:
        st.caption(f"Note: {w}")
    if res.task == "profanity":
        render_profanity(res)
    else:
        render_compliance(call, res)

    m = st.columns(5 if res.method in ("llm", "cascade") else 3)
    m[0].metric("Confidence", "n/a" if res.confidence is None else f"{res.confidence:.3f}",
                help="Type: " + (res.confidence_type or "unspecified"))
    m[1].metric("Confidence type", res.confidence_type or "-")
    m[2].metric("Latency", f"{res.latency_ms:.0f} ms")
    if len(m) == 5:
        m[3].metric("Tokens in / out", f"{res.tokens_in} / {res.tokens_out}")
        m[4].metric("Cost", f"${res.cost_usd:.5f}")
    meta = [f"system {res.approach}-{res.method}"]
    if res.model:
        meta.append(f"model {res.model}")
    if res.prompt_version:
        meta.append(f"prompt {res.prompt_version}")
    if res.chunked:
        meta.append("chunked input")
    st.caption(" | ".join(meta))

    st.subheader("Transcript")
    st.markdown(C.transcript_html(call, res), unsafe_allow_html=True)


# ----------------------------------------------------------------------------------------------- tabs
tab_an, tab_cmp, tab_batch = st.tabs(["Analyze", "Compare all methods", "Batch"])

with tab_an:
    st.file_uploader(f"Upload a call transcript (JSON, max {max_upload_mb():g} MB)", type=["json"], key="upload")
    call, err = current_call()
    if err:
        st.error(err)
    elif call is None:
        st.info("Upload a JSON transcript or pick a sample call in the sidebar.")
    if call is not None:
        st.markdown(f"**Call:** `{call.call_id}` - {len(call.utterances)} utterances")
        if call.warnings:
            st.warning("Input was auto-fixed while loading:\n\n" + "\n".join(f"- {w}" for w in call.warnings))
        run_key = (call.call_id, len(call.utterances), task, approach, method)
        if st.button("Analyze", type="primary", key="run"):
            with st.spinner(f"Running {approach}-{method} ..."):
                st.session_state["outcome"] = (run_key, C.safe_run(call, task, approach, method))
        stored = st.session_state.get("outcome")
        if stored and stored[0] == run_key:
            show_outcome(call, stored[1])
        else:
            st.caption("Choose task, approach and method in the sidebar, then press Analyze.")
            with st.expander("Transcript", expanded=False):
                st.markdown(C.transcript_html(call, None), unsafe_allow_html=True)

with tab_cmp:
    call_c, err_c = current_call()
    if call_c is None:
        st.info(err_c or "Upload a call or pick a sample first.")
    else:
        st.markdown(f"Runs all 7 systems on `{call_c.call_id}` for the task **{task_label}**.")
        if not has_key:
            st.caption(C.LLM_MSG + " LLM systems are skipped; the cascade runs degraded.")
        if st.button("Run all systems", key="run_all"):
            with st.spinner("Running 7 systems ..."):
                st.session_state["compare"] = ((call_c.call_id, task), C.compare_rows(call_c, task, has_key))
        stored = st.session_state.get("compare")
        if stored and stored[0] == (call_c.call_id, task):
            st.dataframe(pd.DataFrame(stored[1]), hide_index=True, width="stretch")

with tab_batch:
    st.markdown(f"Upload a ZIP of JSON transcripts. Runs the selected system (**{approach}-{method}**, "
                f"{task_label}) on each file and returns a CSV.")
    zup = st.file_uploader("ZIP of JSON files (max 20 MB)", type=["zip"], key="zip")
    if method == "llm" and not has_key:
        st.warning(C.LLM_MSG + " Choose a non-LLM method for batch runs.")
    elif zup is not None:
        zdata = zup.getvalue()
        if len(zdata) > 20 * 1024 * 1024:
            st.error("ZIP is larger than 20 MB.")
        elif st.button("Run batch", key="run_batch"):
            with st.spinner("Processing ..."):
                rows, problems = C.batch_from_zip(zdata, task, approach, method)
            for p in problems:
                st.warning(p)
            if rows:
                df = pd.DataFrame(rows)
                st.dataframe(df, hide_index=True, width="stretch")
                st.download_button("Download CSV", df.to_csv(index=False).encode("utf-8"),
                                   file_name=f"results_{task}_{approach}-{method}.csv", mime="text/csv")
