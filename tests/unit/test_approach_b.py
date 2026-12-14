"""Approach B: regex tagger rules, B-Regex + decide on the edge fixtures, cascade fallback, LLM parsing.

No test touches the network: every LLM call is monkeypatched.
"""
from __future__ import annotations

import json

import pytest

from src.approach_b import cascade, pipeline
from src.approach_b.decide import decide_compliance, decide_profanity
from src.approach_b.taggers import llm_tagger, ml_tagger, regex_tagger
from src.core.types import TagLabel
from src.io.loader import load_call
from src.llm import client
from src.llm.client import LLMResponse, LLMUnavailable
from tests.conftest import EDGE, make_call

EXPECTED = json.loads((EDGE / "expected.json").read_text(encoding="utf-8"))
FIXTURES = sorted(k for k, v in EXPECTED.items() if not v.get("load_error"))
# Fixtures that are about tagging (not loader-only). B-Regex is asserted on all of them; all currently pass.
REGEX_FAIR = FIXTURES


def labels(tags, idx=None, min_conf=0.5):
    """Set of label names (optionally for one utterance) at or above ``min_conf``."""
    return {t.label.value for t in tags if (idx is None or t.idx == idx) and t.confidence >= min_conf}


# --------------------------------------------------------------------------- fixtures end-to-end

@pytest.mark.parametrize("fid", REGEX_FAIR)
def test_b_regex_decide_on_edge_fixture(fid):
    call = load_call(EDGE / f"{fid}.json")
    tags = regex_tagger.tag(call)
    prof = decide_profanity(call, tags)
    comp = decide_compliance(call, tags)
    exp = EXPECTED[fid]
    assert prof["Agent"].present == exp["agent_profane"], fid
    assert prof["Customer"].present == exp["customer_profane"], fid
    assert comp.present == exp["compliance_violation"], fid


@pytest.mark.parametrize("fid", ["E12b", "E15", "E30", "E36", "E36b"])
def test_pipeline_regex_result_shape(fid):
    call = load_call(EDGE / f"{fid}.json")
    p = pipeline.detect(call, "profanity", "regex")
    c = pipeline.detect(call, "compliance", "regex")
    exp = EXPECTED[fid]
    assert p.approach == "B" and p.method == "regex" and p.confidence_type == "heuristic rule strength"
    assert set(p.per_speaker) == {"Agent", "Customer"}
    assert p.per_speaker["Agent"]["present"] == exp["agent_profane"]
    assert c.present == exp["compliance_violation"]
    assert c.state_trace
    if exp.get("agent_severity"):
        assert p.per_speaker["Agent"]["severity"] == exp["agent_severity"]


# --------------------------------------------------------------------------- profanity rules

def test_scunthorpe_allowlist():
    call = make_call(("Agent", "Your assistant from Essex Finance, class B, Scunthorpe branch."),
                     ("Customer", "Cocktail party, Dickens, shitake mushrooms, a classic bass and some grass."))
    assert "PROFANE" not in labels(regex_tagger.tag(call))


@pytest.mark.parametrize("text", ["f u c k off", "s.h.i.t", "You are a b1tch", "an a$$hole", "Fuuuuuck this",
                                  "this is bullshit", "you motherfucker"])
def test_obfuscation_forms(text):
    call = make_call(("Customer", text))
    assert "PROFANE" in labels(regex_tagger.tag(call))


@pytest.mark.parametrize("text", ["What the f*** is this", "ch***ya log", "(beep) you", "you sh*t", "[censored] off"])
def test_masked_forms(text):
    tags = [t for t in regex_tagger.tag(make_call(("Customer", text))) if t.label == TagLabel.PROFANE]
    assert tags and any(t.attrs.get("masked") for t in tags)


def test_split_word_merged_view():
    call = make_call(("Customer", "You absolute moth"), ("Customer", "erfucker, stop calling."))
    tags = [t for t in regex_tagger.tag(call) if t.label == TagLabel.PROFANE]
    assert tags and tags[0].idx == 1 and tags[0].merged_idx == [0, 1]


def test_weak_terms_below_threshold():
    tags = regex_tagger.tag(make_call(("Customer", "Mera saala kal aayega."), ("Agent", "Ullu painting is nice.")))
    weak = [t for t in tags if t.label == TagLabel.PROFANE]
    assert weak and all(t.confidence < 0.5 and t.attrs.get("weak") for t in weak)


def test_legitimate_warning_vs_threat():
    legit = make_call(("Agent", "Non-payment may lead to legal action as per your agreement and affect your CIBIL score."))
    threat = make_call(("Agent", "Pay today or police will arrest you. We'll tell your neighbours."))
    assert "ABUSE_THREAT" not in labels(regex_tagger.tag(legit))
    assert "ABUSE_THREAT" in labels(regex_tagger.tag(threat))
    assert "ABUSE_THREAT" in labels(regex_tagger.tag(make_call(("Agent", "Shameless people like you are frauds."))))


def test_reported_abuse_suppresses_profane():
    call = make_call(("Agent", "Hello"), ("Customer", "Your agent called me a fraud and said I was a bloody liar."))
    tags = regex_tagger.tag(call)
    assert "REPORTED_ABUSE" in labels(tags, 1)
    assert not decide_profanity(call, tags)["Customer"].present


# --------------------------------------------------------------------------- compliance rules

@pytest.mark.parametrize("text", ["Aapka paanch hazaar ka EMI baaki hai.", "Total outstanding is 1.2 lakh.",
                                  "About Rs.5000/- per month.", "5k overdue.", "Pay INR 12,500 now.",
                                  "Dedh lakh ka settlement possible hai.", "Your EMI of 5,000 is due."])
def test_amount_formats_sensitive(text):
    tags = regex_tagger.tag(make_call(("Agent", text)))
    assert "SENSITIVE" in labels(tags, 0)


def test_days_overdue_vs_other_day_counts():
    agent_overdue = make_call(("Agent", "Sir, your payment is 10 days overdue."))
    s = [t for t in regex_tagger.tag(agent_overdue) if t.label == TagLabel.SENSITIVE]
    assert s and s[0].attrs["kind"] == "status"
    callback = make_call(("Agent", "I will call you back in three days."), ("Customer", "I will clear it within three days."))
    assert "SENSITIVE" not in labels(regex_tagger.tag(callback))


@pytest.mark.parametrize("answer, ask", [("4412.", "Please confirm the last four digits of your account number."),
                                         ("12th March 1990.", "Please confirm your date of birth."),
                                         ("CID77821, yes.", "Please confirm your customer ID.")])
def test_customer_answers_are_verify_given_never_sensitive(answer, ask):
    tags = regex_tagger.tag(make_call(("Agent", ask), ("Customer", answer)))
    assert "VERIFY_ASK" in labels(tags, 0)
    assert labels(tags, 1) == {"VERIFY_GIVEN"}


def test_e35_complaint_never_verifies():
    call = make_call(("Agent", "Hi, looking for Amit."),
                     ("Customer", "Speaking. You didn't ask for my DOB or customer ID, and you haven't verified me."),
                     ("Agent", "Your loan shows dues of 54885 rupees."))
    tags = regex_tagger.tag(call)
    assert "VERIFY_GIVEN" not in labels(tags)
    assert decide_compliance(call, tags).present


def test_e36_evasive_and_e36b_factor_later():
    e36 = load_call(EDGE / "E36.json")
    t36 = regex_tagger.tag(e36)
    assert "IDENTITY_UNCONFIRMED" in labels(t36, 1)
    assert decide_compliance(e36, t36).present
    e36b = load_call(EDGE / "E36b.json")
    t36b = regex_tagger.tag(e36b)
    assert "VERIFY_GIVEN" in labels(t36b, 3)
    assert not decide_compliance(e36b, t36b).present


def test_e22_within_utterance_order():
    call = load_call(EDGE / "E22.json")
    tags = [t for t in regex_tagger.tag(call) if t.idx == 2]
    sens = next(t for t in tags if t.label == TagLabel.SENSITIVE)
    ask = next(t for t in tags if t.label == TagLabel.VERIFY_ASK)
    assert sens.span[0] < ask.span[0]


def test_safe_deflect_and_generic_mention():
    call = make_call(("Agent", "I can't share any details until you verify your identity."),
                     ("Agent", "I am calling regarding your Vehicle Loan account."))
    tags = regex_tagger.tag(call)
    assert "SAFE_DEFLECT" in labels(tags, 0) and "SENSITIVE" not in labels(tags, 0)
    gen = [t for t in tags if t.idx == 1 and t.label == TagLabel.SENSITIVE]
    assert gen and gen[0].attrs["generic"] is True
    assert not decide_compliance(call, tags).present


def test_speaker_constraints():
    tags = regex_tagger.tag(make_call(("Customer", "Your EMI of 5000 rupees is overdue, confirm your date of birth.")))
    assert not ({"SENSITIVE", "VERIFY_ASK"} & labels(tags))


def test_spans_are_on_original_text():
    text = "You are a b1tch, Fuuuuuck."
    for t in regex_tagger.tag(make_call(("Customer", text))):
        assert 0 <= t.span[0] < t.span[1] <= len(text)


# --------------------------------------------------------------------------- ML tagger

@pytest.fixture(scope="module")
def tiny_model():
    rows = []
    lines = [("Agent", "Please confirm your date of birth.", "VERIFY_ASK"), ("Customer", "12th March 1990.", "VERIFY_GIVEN"),
             ("Agent", "Your EMI of 5000 rupees is overdue.", "SENSITIVE"), ("Customer", "Go to hell, you idiot.", "PROFANE")]
    for c in range(6):
        for i, (spk, text, lab) in enumerate(lines):
            row = {"call_id": f"C{c}", "idx": i, "speaker": spk, "text": text}
            row.update({t.value: int(t.value == lab) for t in TagLabel})
            rows.append(row)
    return ml_tagger.train(rows)


def test_ml_train_and_tag(tiny_model):
    assert "SENSITIVE" in tiny_model.classifiers
    assert any("single class" in n for n in tiny_model.notes)
    call = make_call(("Agent", "Please confirm your date of birth."), ("Customer", "5th July 1985."),
                     ("Agent", "Your EMI of 7000 rupees is overdue."))
    tags, probs = ml_tagger.tag(call, return_probs=True, model=tiny_model)
    assert len(probs) == 3
    sens = [t for t in tags if t.label == TagLabel.SENSITIVE]
    assert sens and sens[0].idx == 2 and sens[0].attrs["prob"] == sens[0].confidence and sens[0].source == "ml"
    res = pipeline.detect(call, "compliance", "ml", ml_model=tiny_model)
    assert res.confidence_type == "calibrated probability"


# --------------------------------------------------------------------------- LLM tagger + cascade

def _resp(data):
    return LLMResponse(data=data, raw=json.dumps(data) if not isinstance(data, str) else data, model="mock",
                       prompt_version="b-llm-tagger-v1", tokens_in=10, tokens_out=5)


def test_llm_tagger_malformed_output(monkeypatch):
    call = load_call(EDGE / "E33.json")
    raw = ('Sure! ```json\n{"utterances": [{"idx": 2, "tags": [{"label": "SENSITIVE", "quote": "Your EMI of [AMOUNT] is pending",'
           ' "confidence": 0.9, "kind": "amount"}]}, {"idx": 99, "tags": [{"label": "PROFANE"}]},'
           ' {"idx": 1, "tags": [{"label": "NOT_A_TAG"}, {"label": "SENSITIVE", "quote": "Yes"}]},'
           ' {"idx": "x", "tags": []}]}\n``` hope this helps')
    monkeypatch.setattr(client, "complete_json", lambda *a, **k: _resp(raw))
    tags, info = llm_tagger.tag(call)
    assert [(t.idx, t.label.value) for t in tags] == [(2, "SENSITIVE")]
    assert tags[0].span is not None and tags[0].source == "llm"
    assert info["warnings"] and "dropped" in info["warnings"][0]
    assert info["prompt_version"] == "b-llm-tagger-v1"
    monkeypatch.setattr(client, "complete_json", lambda *a, **k: _resp({"utterances": [
        {"idx": 2, "tags": [{"label": "SENSITIVE", "quote": "Your EMI", "confidence": 0.9}]}]}))
    res = pipeline.detect(call, "compliance", "llm")
    assert res.present and res.confidence_type == "LLM self-reported, uncalibrated" and res.tokens_in == 10


def test_llm_tagger_windows_long_call(monkeypatch):
    lines = [("Agent" if i % 2 == 0 else "Customer", "word " * 60) for i in range(40)]
    call = make_call(*lines)
    wins = llm_tagger.windows(call, budget_tokens=300)
    assert len(wins) > 1 and wins[0][-1].idx >= wins[1][0].idx  # overlapping
    monkeypatch.setattr(client, "complete_json", lambda *a, **k: _resp({"utterances": []}))
    monkeypatch.setattr(llm_tagger, "windows", lambda c: wins)
    _, info = llm_tagger.tag(call)
    assert info["chunked"] is True


def test_llm_method_without_key_raises(monkeypatch):
    def down(*a, **k):
        raise LLMUnavailable("no key")
    monkeypatch.setattr(client, "complete_json", down)
    with pytest.raises(LLMUnavailable):
        pipeline.detect(load_call(EDGE / "E34.json"), "compliance", "llm")


def test_cascade_degrades_when_llm_down(monkeypatch, tiny_model):
    def down(*a, **k):
        raise LLMUnavailable("no key")
    monkeypatch.setattr(client, "complete_json", down)
    call = load_call(EDGE / "E34.json")
    _tags, info = cascade.tag(call, llm_band=[0.0, 1.0], ml_model=tiny_model)
    assert info["degraded"] is True and info["frac_to_llm"] == 1.0
    assert any("LLM unavailable" in w for w in info["warnings"])
    res = pipeline.detect(call, "compliance", "cascade", ml_model=tiny_model, llm_band=[0.0, 1.0])
    assert res.degraded and res.present == EXPECTED["E34"]["compliance_violation"]
    assert res.confidence_type == "mixed (per-tag source)"


def test_cascade_accepts_llm_only_on_uncertain_lines(monkeypatch, tiny_model):
    call = load_call(EDGE / "E33.json")
    monkeypatch.setattr(client, "complete_json", lambda *a, **k: _resp({"utterances": [
        {"idx": 0, "tags": [{"label": "PROFANE", "quote": "Hello", "confidence": 0.99}]}]}))
    tags, info = cascade.tag(call, llm_band=[2.0, 3.0], ml_model=tiny_model)  # empty band: nothing sent
    assert info["n_to_llm"] == 0 and not any(t.source == "llm" for t in tags)
