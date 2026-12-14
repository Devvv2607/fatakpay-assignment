"""Provider abstraction for LLM calls (default Groq, OpenAI-compatible chat API).

* Keys from the environment / ``.env`` / Streamlit secrets; never logged or cached.
* temperature 0, JSON mode, one retry on invalid JSON, exponential backoff on 429 / 5xx.
* Every call is logged (model, prompt version, tokens, latency, retries, cache hit) to
  ``data/cache/llm_calls.jsonl``; responses are cached by (model, prompt version, input hash).
* ``complete_json_many`` runs a batch concurrently behind a semaphore.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

import httpx

from src.config import ROOT, settings
from src.llm import cache
from src.llm.cost import cost_usd
from src.llm.validate import LLMOutputError, extract_json

LOG_PATH = Path("data/cache/llm_calls.jsonl")
ENDPOINTS = {"groq": "https://api.groq.com/openai/v1/chat/completions"}
KEY_VARS = {"groq": "GROQ_API_KEY"}


class LLMUnavailable(RuntimeError):
    """No key, network failure, or the provider kept failing after retries (E34)."""


@dataclass
class LLMResponse:
    """Parsed result plus measured usage."""

    data: Any
    raw: str
    model: str
    prompt_version: str
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: float = 0.0
    retries: int = 0
    cached: bool = False
    cost_usd: float = 0.0
    meta: dict[str, Any] = field(default_factory=dict)


def _load_dotenv() -> None:
    """Minimal .env reader (no extra dependency). Does not override existing variables."""
    p = ROOT / ".env"
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\s*([A-Z0-9_]+)\s*=\s*(.*)\s*$", line)
        if m and m.group(1) not in os.environ:
            os.environ[m.group(1)] = m.group(2).strip().strip('"').strip("'")


def get_api_key(provider: str = "groq") -> Optional[str]:
    """Return the provider key from env, .env, or Streamlit secrets; None if absent."""
    var = KEY_VARS[provider]
    _load_dotenv()
    if os.environ.get(var):
        return os.environ[var]
    try:  # Streamlit Cloud
        import streamlit as st  # noqa: PLC0415

        return st.secrets.get(var)  # type: ignore[no-any-return]
    except Exception:  # noqa: BLE001
        return None


def llm_available(provider: str = "groq") -> bool:
    """True if a key is configured."""
    return bool(get_api_key(provider))


def read_prompt(name: str) -> tuple[str, str]:
    """Load ``prompts/<name>.md``; returns (text, version) where version comes from a ``version:`` header line."""
    text = (ROOT / "prompts" / f"{name}.md").read_text(encoding="utf-8")
    m = re.search(r"^version:\s*(\S+)", text, re.M)
    return text, (m.group(1) if m else "unversioned")


def _log(record: dict[str, Any]) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG_PATH, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")


async def _acomplete(client: httpx.AsyncClient, system: str, user: str, prompt_version: str,
                     model: Optional[str], provider: str, tag: str) -> LLMResponse:
    cfg = settings()["llm"]
    model = model or cfg["model"]
    key = cache.cache_key(model, prompt_version, system + "\x00" + user)
    hit = cache.get(key)
    if hit is not None:
        resp = LLMResponse(data=hit["data"], raw=hit["raw"], model=model, prompt_version=prompt_version,
                           tokens_in=hit["tokens_in"], tokens_out=hit["tokens_out"], latency_ms=hit["latency_ms"],
                           retries=hit.get("retries", 0), cached=True,
                           cost_usd=cost_usd(model, hit["tokens_in"], hit["tokens_out"]))
        _log({"ts": time.time(), "tag": tag, "model": model, "prompt_version": prompt_version, "cached": True,
              "tokens_in": resp.tokens_in, "tokens_out": resp.tokens_out, "latency_ms": resp.latency_ms})
        return resp
    api_key = get_api_key(provider)
    if not api_key:
        raise LLMUnavailable(f"No {KEY_VARS[provider]} configured.")
    body = {"model": model, "temperature": cfg.get("temperature", 0),
            "response_format": {"type": "json_object"},
            **({"reasoning_effort": cfg["reasoning_effort"]} if cfg.get("reasoning_effort") else {}),
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    headers = {"Authorization": f"Bearer {api_key}"}
    retries, json_retry, delay = 0, False, 2.0
    t0 = time.perf_counter()
    tin = tout = 0
    while True:
        try:
            r = await client.post(ENDPOINTS[provider], json=body, headers=headers, timeout=60)
        except httpx.HTTPError as e:
            if retries >= 4:
                raise LLMUnavailable(f"Network error: {type(e).__name__}") from e
            retries += 1
            await asyncio.sleep(delay)
            delay *= 2
            continue
        if r.status_code == 429 or r.status_code >= 500:
            if retries >= 6:
                raise LLMUnavailable(f"Provider returned {r.status_code} after {retries} retries.")
            retries += 1
            wait = float(r.headers.get("retry-after", delay))
            await asyncio.sleep(min(max(wait, delay), 60))
            delay *= 2
            continue
        if r.status_code != 200:
            raise LLMUnavailable(f"Provider returned {r.status_code}: {r.text[:200]}")
        payload = r.json()
        usage = payload.get("usage", {})
        tin += usage.get("prompt_tokens", 0)
        tout += usage.get("completion_tokens", 0)
        raw = payload["choices"][0]["message"]["content"]
        try:
            data = extract_json(raw)
            break
        except LLMOutputError:
            if json_retry:
                raise
            json_retry = True
            retries += 1
            body["messages"].append({"role": "assistant", "content": raw})
            body["messages"].append({"role": "user", "content": "That was not valid JSON. Reply with the JSON object only."})
    latency = (time.perf_counter() - t0) * 1000
    rec = {"data": data, "raw": raw, "tokens_in": tin, "tokens_out": tout, "latency_ms": latency, "retries": retries}
    cache.put(key, rec)
    _log({"ts": time.time(), "tag": tag, "model": model, "prompt_version": prompt_version, "cached": False,
          "tokens_in": tin, "tokens_out": tout, "latency_ms": latency, "retries": retries})
    return LLMResponse(data=data, raw=raw, model=model, prompt_version=prompt_version, tokens_in=tin,
                       tokens_out=tout, latency_ms=latency, retries=retries, cost_usd=cost_usd(model, tin, tout))


def complete_json(system: str, user: str, prompt_version: str, model: Optional[str] = None,
                  provider: str = "groq", tag: str = "") -> LLMResponse:
    """Synchronous single call. Raises LLMUnavailable / LLMOutputError."""
    async def run() -> LLMResponse:
        async with httpx.AsyncClient() as client:
            return await _acomplete(client, system, user, prompt_version, model, provider, tag)
    return asyncio.run(run())


def complete_json_many(requests: list[tuple[str, str]], prompt_version: str, model: Optional[str] = None,
                       provider: str = "groq", tag: str = "") -> list[LLMResponse | Exception]:
    """Run many (system, user) requests concurrently (semaphore = settings llm.max_concurrency)."""
    sem = asyncio.Semaphore(settings()["llm"].get("max_concurrency", 4))

    async def one(client: httpx.AsyncClient, s: str, u: str) -> LLMResponse | Exception:
        async with sem:
            try:
                return await _acomplete(client, s, u, prompt_version, model, provider, tag)
            except Exception as e:  # noqa: BLE001
                return e

    async def run() -> list[LLMResponse | Exception]:
        async with httpx.AsyncClient() as client:
            return await asyncio.gather(*(one(client, s, u) for s, u in requests))
    return asyncio.run(run())
