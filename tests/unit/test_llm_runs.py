"""Combined A-LLM request, cache reuse, cascade cache_only, llm_plan dry run.

No test touches the network: httpx is patched to a fake transport (or to raise), the cache and log live in tmp_path.
"""
from __future__ import annotations

import json

import httpx
import pytest

from src.approach_a import llm as a_llm
from src.approach_b import cascade
from src.approach_b.taggers import llm_tagger, ml_tagger, regex_tagger
from src.eval import llm_plan
from src.llm import cache, client
from tests.conftest import make_call

M20 = "openai/gpt-oss-20b"


@pytest.fixture
def offline(monkeypatch, tmp_path):
    """Real client code path with an isolated cache / log and a fake HTTP transport that counts posts."""
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path / "llm")
    monkeypatch.setattr(client, "LOG_PATH", tmp_path / "llm_calls.jsonl")
    monkeypatch.setattr(client, "RATELIMIT_PATH", tmp_path / "ratelimit.json")
    monkeypatch.setenv("GROQ_API_KEY", "test-dummy")
    monkeypatch.delenv("LLM_MODEL_OVERRIDE", raising=False)
    monkeypatch.delenv("LLM_CACHE_ONLY", raising=False)
    monkeypatch.setitem(client._STATE, "model_override", None)
    monkeypatch.setitem(client._STATE, "cache_only", False)
    state = {"posts": [], "reply": {}}

    async def fake_post(self, url, json=None, headers=None, timeout=None):  # noqa: A002
        state["posts"].append(json)
        payload = {"choices": [{"message": {"content": __import__("json").dumps(state["reply"])}}],
                   "usage": {"prompt_tokens": 1000, "completion_tokens": 200}}
        return httpx.Response(200, json=payload, request=httpx.Request("POST", url),
                              headers={"x-ratelimit-remaining-requests": "57"})

    monkeypatch.setattr(httpx.AsyncClient, "post", fake_post)
    state["tmp"] = tmp_path
    return state


def _log(tmp) -> list[dict]:
    return [json.loads(x) for x in (tmp / "llm_calls.jsonl").read_text(encoding="utf-8").splitlines()]


COMBINED = {
    "profanity": {"agent": {"present": False, "severity": None, "target": None, "evidence": [], "confidence": 0.9},
                  "customer": {"present": True, "severity": "mild", "target": "situation",
                               "evidence": [{"idx": 1, "quote": "hell"}], "confidence": 0.8}},
    "compliance": {"violation": True, "evidence": [{"idx": 2, "quote": "EMI is bounced", "reason": "status"}],
                   "verified_at_idx": None, "confidence": 0.7},
}


def _call():
    return make_call(("Agent", "Hello, is this Mr. Rohit?"), ("Customer", "Why the hell are you calling again?"),
                     ("Agent", "Your EMI is bounced."))


def test_combined_a_llm_one_request_both_tasks(offline):
    offline["reply"] = COMBINED
    call = _call()
    with client.model_override(M20):
        prof = a_llm.detect(call, "profanity")
        comp = a_llm.detect(call, "compliance")
    assert len(offline["posts"]) == 1  # second task served from the cache
    assert offline["posts"][0]["model"] == M20
    assert prof.present and prof.speakers == ["Customer"] and prof.per_speaker["Customer"]["evidence_idx"] == [1]
    assert comp.present and [e.idx for e in comp.evidence] == [2]
    assert prof.model == comp.model == M20 and prof.prompt_version == "a-llm-combined-v1"
    log = _log(offline["tmp"])
    assert [r["cached"] for r in log] == [False, True]
    assert log[0]["req_hash"] == log[1]["req_hash"] and log[0]["item_id"].startswith(call.call_id)
    assert client.latest_ratelimit()[M20]["x-ratelimit-remaining-requests"] == "57"


def test_combined_missing_task_object_warns(offline):
    offline["reply"] = {"compliance": COMBINED["compliance"]}
    res = a_llm.detect(_call(), "profanity", model=M20)
    assert res.present is False and any("missing 'profanity'" in w for w in res.warnings)


def test_model_override_env_and_explicit(offline, monkeypatch):
    monkeypatch.setenv("LLM_MODEL_OVERRIDE", M20)
    assert client.resolve_model() == M20
    assert client.resolve_model("x/y") == "x/y"


def test_cache_only_miss_raises_without_request(offline):
    with pytest.raises(client.LLMUnavailable):
        client.complete_json("s", "u", "v1", cache_only=True)
    assert offline["posts"] == []


def test_complete_json_many_item_ids(offline):
    offline["reply"] = {"ok": True}
    out = client.complete_json_many([("s", "a"), ("s", "b")], "v1", item_ids=["X", "Y"])
    assert all(isinstance(r, client.LLMResponse) for r in out)
    assert sorted(r["item_id"] for r in _log(offline["tmp"])) == ["X", "Y"]


def _stub_ml(monkeypatch):
    monkeypatch.setattr(regex_tagger, "tag", lambda call: [])
    monkeypatch.setattr(ml_tagger, "tag", lambda call, return_probs=True, model=None:
                        ([], [{"SENSITIVE": 0.5} if i == 2 else {"SENSITIVE": 0.01} for i in range(len(call.utterances))]))


def test_cascade_cache_only_degrades_on_miss(offline, monkeypatch):
    _stub_ml(monkeypatch)
    _tags, info = cascade.tag(_call(), model=M20, cache_only=True)
    assert info["degraded"] is True and offline["posts"] == []


def test_cascade_reuses_b_llm_cache(offline, monkeypatch):
    _stub_ml(monkeypatch)
    call = _call()
    offline["reply"] = {"utterances": [
        {"idx": 1, "tags": [{"label": "PROFANE", "quote": "hell", "confidence": 0.9}]},
        {"idx": 2, "tags": [{"label": "SENSITIVE", "kind": "status", "quote": "EMI is bounced", "confidence": 0.9}]}]}
    tags_b, _ = llm_tagger.tag(call, model=M20)  # the B-LLM run fills the cache
    assert len(offline["posts"]) == 1 and {t.idx for t in tags_b} == {1, 2}
    tags, info = cascade.tag(call, model=M20, cache_only=True)
    assert len(offline["posts"]) == 1  # no new request: same cache key as B-LLM
    assert info["degraded"] is False and info["llm_idx"] == [2]
    assert {t.idx for t in tags if t.source == "llm"} == {2}  # filtered to uncertain lines after the response


def test_llm_plan_dry_run_never_calls_network(monkeypatch, tmp_path, capsys):
    def boom(*a, **k):
        raise AssertionError("network used in dry run")
    monkeypatch.setattr(httpx.AsyncClient, "post", boom)
    monkeypatch.setattr(httpx.AsyncClient, "send", boom)
    monkeypatch.setattr(client, "complete_json", boom)
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path / "empty_cache")
    monkeypatch.setattr(client, "LOG_PATH", tmp_path / "log.jsonl")
    llm_plan.main(["--remaining-20b", "99", "--remaining-120b", "49"])
    out = capsys.readouterr().out
    assert "collapse 200 -> 32" in out and "NEW requests: 32" in out
    assert "dropped (4)" in out and "NEW requests: 62" in out and "DRY RUN: no request was sent." in out
    assert not (tmp_path / "log.jsonl").exists()


def test_llm_plan_execute_respects_budget(monkeypatch, tmp_path):
    monkeypatch.setattr(cache, "CACHE_DIR", tmp_path / "c")
    monkeypatch.setattr(llm_plan, "MANIFEST", tmp_path / "runs.csv")
    calls: list[str] = []

    def fake(system, user, version, model=None, tag="", item_id=None, cache_only=False):
        if cache_only:
            raise client.LLMUnavailable("miss")
        calls.append(item_id)
        return client.LLMResponse(data={}, raw="{}", model=model, prompt_version=version, tokens_in=10, tokens_out=5)
    monkeypatch.setattr(client, "complete_json", fake)
    c1, c2 = _call(), make_call(("Agent", "Different call entirely."))
    c2.call_id = "C2"
    ph = llm_plan.Phase("t", M20, ["B-LLM"], {"C1": c1, "C2": c2},
                        llm_plan._collect("t", M20, ["B-LLM"], {"C1": c1, "C2": c2}))
    rows = llm_plan.execute(ph, budget=1, already=set(), sleep=lambda s: None)
    assert len(calls) == 1
    assert sorted(r["status"] for r in rows) == ["not run (rate limit)", "ok"]
    assert (tmp_path / "runs.csv").exists()
