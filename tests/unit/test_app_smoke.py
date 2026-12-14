"""Smoke tests for the Streamlit app (systems are monkeypatched; no real detector is needed)."""
from __future__ import annotations

from pathlib import Path

import pytest

st_testing = pytest.importorskip("streamlit.testing.v1")
import streamlit as st  # noqa: E402

import src.systems as systems  # noqa: E402
from src.core.types import DetectionResult, Evidence, StateStep  # noqa: E402
from src.llm.client import LLMUnavailable  # noqa: E402

APP = str(Path(__file__).resolve().parents[2] / "app" / "streamlit_app.py")


@pytest.fixture(autouse=True)
def _clear_caches():
    st.cache_data.clear()
    st.cache_resource.clear()
    yield


def _app():
    at = st_testing.AppTest.from_file(APP, default_timeout=60)
    at.run()
    assert not at.exception, at.exception
    return at


def _all_text(at) -> str:
    parts = [m.value for m in at.markdown] + [e.value for e in at.error] + [w.value for w in at.warning]
    parts += [i.value for i in at.info] + [c.value for c in at.caption]
    return "\n".join(str(p) for p in parts)


def _pick_sample(at, prefix: str):
    sb = at.selectbox(key="sample")
    label = next(o for o in sb.options if o.startswith(prefix))
    sb.set_value(label).run()
    assert not at.exception, at.exception
    return at


def _fake(call, task, approach, method):
    u = call.utterances[min(1, len(call.utterances) - 1)]
    ev = Evidence(idx=u.idx, speaker=u.speaker, stime=u.stime, etime=u.etime, text=u.text,
                  span=(0, min(4, len(u.text))), tags=["SENSITIVE"], reason="fake <b>reason</b>")
    return DetectionResult(
        call_id=call.call_id, task=task, approach=approach, method=method, present=True,
        speakers=[u.speaker] if task == "profanity" else [],
        per_speaker={"Agent": {"present": u.speaker == "Agent", "severity": "mild", "target": "customer"},
                     "Customer": {"present": u.speaker == "Customer"}},
        evidence=[ev], reason="FAKE-REASON",
        state_trace=[StateStep(idx=0, stime=0.0, state="UNVERIFIED", event="start"),
                     StateStep(idx=u.idx, stime=u.stime, state="VERIFYING", event="ask")],
        confidence=0.9, confidence_type="calibrated", degraded=(method == "cascade"), latency_ms=12.0)


def test_app_loads():
    at = _app()
    assert any("Collection Call Analysis" in m.value for m in at.markdown)
    assert at.selectbox(key="sample").options[0] == "(none)"
    assert len(at.selectbox(key="sample").options) > 5


@pytest.mark.parametrize("task", ["Profanity Detection", "Privacy & Compliance Violation"])
def test_sample_run_renders(monkeypatch, task):
    monkeypatch.setattr(systems, "run", _fake)
    at = _app()
    at.radio(key="task").set_value(task).run()
    at.radio(key="approach").set_value("B (ours)").run()
    at.radio(key="method").set_value("Cascade").run()
    _pick_sample(at, "Dataset: CALL_0001")
    at.button(key="run").click().run()
    assert not at.exception, at.exception
    text = _all_text(at)
    assert "Present" in text
    assert "Degraded" in text
    assert "fake &lt;b&gt;reason&lt;/b&gt;" in text  # evidence text is escaped
    if task.startswith("Privacy"):
        assert "FAKE-REASON" in text and "fp-tl" in text


def test_llm_unavailable_message(monkeypatch):
    def boom(*a, **k):
        raise LLMUnavailable("no key")

    monkeypatch.setattr(systems, "run", boom)
    at = _app()
    at.radio(key="method").set_value("LLM").run()
    _pick_sample(at, "Edge case E16")
    at.button(key="run").click().run()
    assert not at.exception, at.exception
    assert "GROQ_API_KEY" in _all_text(at)


def test_missing_module_message(monkeypatch):
    def missing(*a, **k):
        raise ModuleNotFoundError("No module named 'src.approach_a.regex'")

    monkeypatch.setattr(systems, "run", missing)
    at = _app()
    _pick_sample(at, "Edge case E09")
    at.button(key="run").click().run()
    assert not at.exception, at.exception
    assert "not available yet" in _all_text(at)


def test_compare_tab(monkeypatch):
    monkeypatch.setattr(systems, "run", _fake)
    at = _app()
    _pick_sample(at, "Dataset: CALL_0002")
    at.button(key="run_all").click().run()
    assert not at.exception, at.exception
    df = at.dataframe[0].value
    assert list(df["system"]) == list(systems.SYSTEMS)
