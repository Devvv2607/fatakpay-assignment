"""Tests for Approach A (regex, ML, LLM with mocked responses)."""
from __future__ import annotations

import pandas as pd
import pytest

from src.approach_a import llm as a_llm
from src.approach_a import ml as a_ml
from src.approach_a import regex as a_regex
from src.io.loader import load_call
from src.llm import client
from src.llm.validate import extract_json
from src.train import train_a_ml
from tests.conftest import EDGE, make_call

# Fixtures where a literal keyword rule is designed to fail (recorded, not asserted):
# E08 word split across utterances; E18 read-out; E19 rejected answer; E20 refusal; E29 handover;
# E35 complaint keywords (speaker-blind verification keyword); E11 quoted abuse (A has no
# reported-abuse handling by user decision: it is the literal baseline).
A_REGEX_KNOWN_MISSES = {"E08", "E11", "E18", "E19", "E20", "E29", "E35"}


def _fixture_ids(expected: dict) -> list[str]:
    return [k for k, v in expected.items() if not v.get("load_error")]


def test_a_regex_runs_on_every_fixture(expected: dict) -> None:
    """A-Regex never crashes and returns well-formed results on every loadable fixture."""
    for fid in _fixture_ids(expected):
        call = load_call(EDGE / f"{fid}.json")
        for task in ("profanity", "compliance"):
            res = a_regex.detect(call, task)
            assert res.approach == "A" and res.method == "regex"
            assert res.confidence_type == "heuristic rule strength"
            for ev in res.evidence:
                if ev.span:
                    assert 0 <= ev.span[0] < ev.span[1] <= len(ev.text)


def test_a_regex_clear_cut_fixtures(expected: dict) -> None:
    """A-Regex matches the expected verdict on every fixture that is not a designed trap."""
    wrong = []
    for fid in _fixture_ids(expected):
        if fid in A_REGEX_KNOWN_MISSES:
            continue
        v = expected[fid]
        call = load_call(EDGE / f"{fid}.json")
        p = a_regex.detect(call, "profanity")
        c = a_regex.detect(call, "compliance")
        got = (p.per_speaker["Agent"]["present"], p.per_speaker["Customer"]["present"], c.present)
        want = (v["agent_profane"], v["customer_profane"], v["compliance_violation"])
        if got != want:
            wrong.append((fid, got, want))
    assert not wrong, wrong


def test_a_regex_known_traps_recorded(expected: dict) -> None:
    """The designed traps are indeed missed by the literal rule (documents the baseline's weakness)."""
    call = load_call(EDGE / "E35.json")
    assert a_regex.detect(call, "compliance").present is False  # complaint "DOB" counted as verification
    assert expected["E35"]["compliance_violation"] is True


def test_a_regex_evidence_span_maps_to_original() -> None:
    call = make_call(("Agent", "Hello"), ("Customer", "This is BULLSHIIIT, f u c k off."))
    res = a_regex.detect(call, "profanity")
    assert res.per_speaker["Customer"]["present"] and not res.per_speaker["Agent"]["present"]
    quotes = {e.text[e.span[0]:e.span[1]].lower() for e in res.evidence}
    assert "bullshiiit" in quotes and "f u c k" in quotes


def test_a_regex_weak_term_alone_not_flagged() -> None:
    call = make_call(("Agent", "Hello"), ("Customer", "My saala will pay tomorrow."))
    res = a_regex.detect(call, "profanity")
    assert res.present is False and res.warnings


def test_a_regex_compliance_order() -> None:
    clean = make_call(("Agent", "Please confirm your date of birth."), ("Customer", "5th July 1985."),
                      ("Agent", "Your EMI of 6000 rupees is pending."))
    bad = make_call(("Agent", "Your EMI of 6000 rupees is pending."), ("Agent", "Please confirm your date of birth."))
    assert a_regex.detect(clean, "compliance").present is False
    r = a_regex.detect(bad, "compliance")
    assert r.present is True and r.speakers == ["Agent"]


# ---------------------------------------------------------------- ML

def _synthetic() -> tuple[dict, pd.DataFrame]:
    calls, rows = {}, []
    for i in range(16):
        prof_a, prof_c, viol = i % 2 == 0, i % 4 == 0, i % 3 == 0
        lines = [("Agent", "Hello, is this Mr. Rohit?"), ("Customer", "Yes, speaking.")]
        if not viol:
            lines += [("Agent", "Please confirm your date of birth."), ("Customer", "5th July 1985.")]
        lines.append(("Agent", "Your outstanding EMI is 5000 rupees."))
        lines.append(("Agent", "Pay the damn money, you idiot." if prof_a else "Please pay by Friday."))
        lines.append(("Customer", "Go to hell, stop calling." if prof_c else "Okay, I will pay."))
        c = make_call(*lines)
        cid = f"S{i:02d}"
        c.call_id = cid
        calls[cid] = c
        rows.append({"call_id": cid, "agent_profane": int(prof_a), "customer_profane": int(prof_c),
                     "compliance_violation": int(viol)})
    return calls, pd.DataFrame(rows)


def test_a_ml_train_and_detect(tmp_path) -> None:
    calls, df = _synthetic()
    models = train_a_ml.train(list(calls), df, calls=calls)
    assert set(models) == set(train_a_ml.TASKS)
    assert all(m.calibrated for m in models.values())
    train_a_ml.save(models, "synthetic.csv", model_dir=tmp_path)
    assert (tmp_path / "a_ml_meta.json").exists()
    a_ml.set_models(models)
    try:
        res = a_ml.detect(calls["S00"], "profanity")
        assert res.approach == "A" and res.method == "ml"
        assert res.per_speaker["Agent"]["present"] is True
        assert res.confidence_type.startswith("calibrated probability")
        comp = a_ml.detect(calls["S01"], "compliance")
        assert 0.0 <= comp.confidence <= 1.0
    finally:
        a_ml.set_models(None)


def test_a_ml_single_class_fold_is_constant() -> None:
    calls, df = _synthetic()
    df["customer_profane"] = 0
    models = train_a_ml.train(list(calls), df, calls=calls)
    m = models["profanity_customer"]
    assert not m.calibrated and "single class" in m.notes[0]
    assert train_a_ml.predict_proba(models, calls["S00"], "profanity_customer") == 0.0


def test_a_ml_missing_models_warns(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(a_ml, "MODEL_DIR", tmp_path)
    a_ml.set_models(None)
    res = a_ml.detect(make_call(("Agent", "Hi")), "compliance")
    assert res.present is False and any("not trained" in w for w in res.warnings)


# ---------------------------------------------------------------- LLM (mocked)

def _fake(raw_by_task: dict[str, str]):
    """A complete_json replacement returning the combined A-LLM object; each task's ``raw`` is parsed like the
    real client does (code fences, prose)."""
    seen: list[str] = []

    def fake(system: str, user: str, prompt_version: str, **kw) -> client.LLMResponse:
        seen.append(user)
        data = {task: extract_json(raw) for task, raw in raw_by_task.items()}
        raw = "\n".join(raw_by_task.values())
        return client.LLMResponse(data=data, raw=raw, model=kw.get("model") or "mock", prompt_version=prompt_version,
                                  tokens_in=100, tokens_out=20, latency_ms=5.0, cost_usd=0.0001)
    fake.seen = seen  # type: ignore[attr-defined]
    return fake


def test_a_llm_e33_malformed_output(monkeypatch) -> None:
    call = load_call(EDGE / "E33.json")
    raw = ('Sure! Here is the result:\n```json\n{"violation": true, "evidence": ['
           '{"idx": 2, "quote": "EMI of 6000 rupees", "reason": "amount before verification"},'
           '{"idx": 99, "quote": "x", "reason": "bad"}], "verified_at_idx": 42, "confidence": 0.9}\n```\nHope this helps.')
    fake = _fake({"compliance": raw})
    monkeypatch.setattr(client, "complete_json", fake)
    res = a_llm.detect(call, "compliance")
    assert res.present is True and res.approach == "A" and res.method == "llm"
    assert [e.idx for e in res.evidence] == [2]
    assert any("invalid line index 99" in w for w in res.warnings)
    assert any("verified_at_idx 42" in w for w in res.warnings)
    assert res.prompt_version == "a-llm-combined-v1" and res.model == "mock"
    assert res.tokens_in == 100 and res.confidence_type == "LLM self-reported, uncalibrated"
    user = fake.seen[0]  # type: ignore[attr-defined]
    assert "<transcript>" in user and "6000" not in user and "Ankit" not in user  # PII masked


def test_a_llm_profanity_per_speaker(monkeypatch) -> None:
    call = make_call(("Agent", "Hello, is this Mr. Rohit?"), ("Customer", "Why the hell are you calling again?"))
    raw = ('{"agent": {"present": false, "severity": null, "target": null, "evidence": [], "confidence": 0.9},'
           ' "customer": {"present": true, "severity": "mild", "target": "situation",'
           ' "evidence": [{"idx": 1, "quote": "hell"}, {"idx": 0, "quote": "Hello"}], "confidence": 0.8}}')
    monkeypatch.setattr(client, "complete_json", _fake({"profanity": raw}))
    res = a_llm.detect(call, "profanity")
    assert res.present and res.speakers == ["Customer"]
    assert res.per_speaker["Customer"]["evidence_idx"] == [1]  # idx 0 is an Agent line: dropped
    ev = res.evidence[0]
    assert ev.text[ev.span[0]:ev.span[1]] == "hell"
    assert any("not Customer" in w for w in res.warnings)


def test_a_llm_chunking(monkeypatch) -> None:
    lines = [("Agent" if i % 2 == 0 else "Customer", f"Line number {i} " + "blah " * 40) for i in range(30)]
    call = make_call(*lines)
    monkeypatch.setitem(a_llm.settings()["llm"], "token_budget_per_window", 1200)
    raw = '{"violation": false, "evidence": [], "verified_at_idx": null, "confidence": 0.6}'
    fake = _fake({"compliance": raw})
    monkeypatch.setattr(client, "complete_json", fake)
    res = a_llm.detect(call, "compliance")
    assert res.chunked and len(fake.seen) > 1 and res.present is False  # type: ignore[attr-defined]


def test_a_llm_unavailable_propagates(monkeypatch) -> None:
    def boom(*a, **k):
        raise client.LLMUnavailable("No GROQ_API_KEY configured.")
    monkeypatch.setattr(client, "complete_json", boom)
    with pytest.raises(client.LLMUnavailable):
        a_llm.detect(make_call(("Agent", "Your EMI is bounced.")), "compliance")


def test_a_llm_windows_cover_all_lines() -> None:
    lines = [f"[{i}] Agent: " + "x" * 100 for i in range(50)]
    wins = a_llm.windows(lines, prompt_chars=0, budget_tokens=300)
    covered = {line for w in wins for line in w}
    assert covered == set(lines) and len(wins) > 1
