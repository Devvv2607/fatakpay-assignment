"""Provider abstraction for LLM calls (default Groq, OpenAI-compatible chat API).

* Keys from the environment / ``.env`` / Streamlit secrets; never logged or cached.
* temperature 0, JSON mode, one retry on invalid JSON, exponential backoff on 429 / 5xx.
* Every call is logged (model, prompt version, tokens, latency, retries, cache hit) to
  ``data/cache/llm_calls.jsonl``; responses are cached by (model, prompt version, input hash).
* ``complete_json_many`` runs a batch concurrently behind a semaphore.
* Model resolution: explicit ``model`` argument > :func:`set_model_override` / :func:`model_override`
  > env ``LLM_MODEL_OVERRIDE`` > ``settings.llm.model`` (evaluation pins openai/gpt-oss-20b this way).
* Each log line carries ``req_hash`` (first 16 hex of the cache key) and an optional caller ``item_id``.
* ``cache_only=True`` (argument, :func:`set_cache_only` or env ``LLM_CACHE_ONLY=1``) serves cache hits only and
  raises :class:`LLMUnavailable` on a miss, so no request is sent.
* The latest rate-limit headers of every real response are saved to ``data/cache/ratelimit_latest.json``.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator, Optional

import httpx

from src.config import ROOT, settings
from src.llm import cache
from src.llm.cost import cost_usd
from src.llm.validate import LLMOutputError, extract_json

LOG_PATH = Path("data/cache/llm_calls.jsonl")
ENDPOINTS = {"groq": "https://api.groq.com/openai/v1/chat/completions"}
KEY_VARS = {"groq": "GROQ_API_KEY"}
RATELIMIT_PATH = Path("data/cache/ratelimit_latest.json")
MAX_RETRIES_429 = 6  # retries on 429 / 5xx before LLMUnavailable (llm_plan lowers it)
_STATE: dict[str, Any] = {"model_override": None, "cache_only": False}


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


def set_model_override(model: Optional[str]) -> None:
    """Pin the model for every call that does not pass ``model`` explicitly (None clears it)."""
    _STATE["model_override"] = model


@contextlib.contextmanager
def model_override(model: Optional[str]) -> Iterator[None]:
    """Context manager form of :func:`set_model_override`."""
    old = _STATE["model_override"]
    _STATE["model_override"] = model
    try:
        yield
    finally:
        _STATE["model_override"] = old


def set_cache_only(flag: bool) -> None:
    """Globally serve cache hits only (a miss raises LLMUnavailable; nothing is sent)."""
    _STATE["cache_only"] = bool(flag)


def cache_only_active(explicit: bool = False) -> bool:
    """True if cache-only mode is on (argument, setter or env ``LLM_CACHE_ONLY=1``)."""
    return bool(explicit or _STATE["cache_only"] or os.environ.get("LLM_CACHE_ONLY", "") in ("1", "true", "True"))


def resolve_model(model: Optional[str] = None) -> str:
    """Explicit model > override setter > env LLM_MODEL_OVERRIDE > settings.llm.model."""
    return (model or _STATE["model_override"] or os.environ.get("LLM_MODEL_OVERRIDE")
            or settings()["llm"]["model"])


def request_key(system: str, user: str, prompt_version: str, model: Optional[str] = None) -> str:
    """Cache key of a request exactly as :func:`complete_json` computes it."""
    return cache.cache_key(resolve_model(model), prompt_version, system + "\x00" + user)


def is_cached(system: str, user: str, prompt_version: str, model: Optional[str] = None) -> bool:
    """True if this exact request is already in the response cache (no network)."""
    return cache.get(request_key(system, user, prompt_version, model)) is not None


def _save_ratelimit(model: str, status: int, headers: Any) -> None:
    """Persist the x-ratelimit-* headers of the latest real response, per model."""
    try:
        rl = {k.lower(): v for k, v in headers.items() if k.lower().startswith("x-ratelimit") or k.lower() == "retry-after"}
        if not rl:
            return
        data = json.loads(RATELIMIT_PATH.read_text(encoding="utf-8")) if RATELIMIT_PATH.exists() else {}
        data[model] = {"ts": time.time(), "status": status, **rl}
        RATELIMIT_PATH.parent.mkdir(parents=True, exist_ok=True)
        RATELIMIT_PATH.write_text(json.dumps(data, indent=1), encoding="utf-8")
    except Exception:  # noqa: BLE001  (bookkeeping must never break a call)
        pass


def latest_ratelimit() -> dict[str, Any]:
    """{model: {header: value, ts, status}} from the last real responses, or {}."""
    try:
        return json.loads(RATELIMIT_PATH.read_text(encoding="utf-8")) if RATELIMIT_PATH.exists() else {}
    except (OSError, ValueError):
        return {}


def _log(record: dict[str, Any]) -> None:
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG_PATH, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")


async def _acomplete(client: httpx.AsyncClient, system: str, user: str, prompt_version: str,
                     model: Optional[str], provider: str, tag: str, item_id: Optional[str] = None,
                     cache_only: bool = False) -> LLMResponse:
    cfg = settings()["llm"]
    model = resolve_model(model)
    key = cache.cache_key(model, prompt_version, system + "\x00" + user)
    ids = {"req_hash": key[:16], **({"item_id": item_id} if item_id is not None else {})}
    hit = cache.get(key)
    if hit is not None:
        resp = LLMResponse(data=hit["data"], raw=hit["raw"], model=model, prompt_version=prompt_version,
                           tokens_in=hit["tokens_in"], tokens_out=hit["tokens_out"], latency_ms=hit["latency_ms"],
                           retries=hit.get("retries", 0), cached=True,
                           cost_usd=cost_usd(model, hit["tokens_in"], hit["tokens_out"]))
        resp.meta.update(ids)
        _log({"ts": time.time(), "tag": tag, "model": model, "prompt_version": prompt_version, "cached": True,
              "tokens_in": resp.tokens_in, "tokens_out": resp.tokens_out, "latency_ms": resp.latency_ms, **ids})
        return resp
    if cache_only_active(cache_only):
        raise LLMUnavailable(f"cache_only: request {key[:16]} not cached; no request sent.")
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
        _save_ratelimit(model, r.status_code, r.headers)
        if r.status_code == 429 and str(r.headers.get("x-ratelimit-remaining-requests", "")).strip() == "0":
            raise LLMUnavailable("Provider returned 429 with x-ratelimit-remaining-requests=0 (daily request limit).")
        if r.status_code == 429 or r.status_code >= 500:
            if retries >= MAX_RETRIES_429:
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
          "tokens_in": tin, "tokens_out": tout, "latency_ms": latency, "retries": retries, **ids})
    return LLMResponse(data=data, raw=raw, model=model, prompt_version=prompt_version, tokens_in=tin,
                       tokens_out=tout, latency_ms=latency, retries=retries, cost_usd=cost_usd(model, tin, tout),
                       meta=dict(ids))


def complete_json(system: str, user: str, prompt_version: str, model: Optional[str] = None,
                  provider: str = "groq", tag: str = "", item_id: Optional[str] = None,
                  cache_only: bool = False) -> LLMResponse:
    """Synchronous single call. Raises LLMUnavailable / LLMOutputError.

    ``item_id`` is logged with the request hash; ``cache_only`` raises LLMUnavailable on a cache miss.
    """
    async def run() -> LLMResponse:
        async with httpx.AsyncClient() as client:
            return await _acomplete(client, system, user, prompt_version, model, provider, tag, item_id, cache_only)
    return asyncio.run(run())


def complete_json_many(requests: list[tuple[str, str]], prompt_version: str, model: Optional[str] = None,
                       provider: str = "groq", tag: str = "", item_ids: Optional[list[Optional[str]]] = None,
                       cache_only: bool = False) -> list[LLMResponse | Exception]:
    """Run many (system, user) requests concurrently (semaphore = settings llm.max_concurrency).

    ``item_ids`` (optional, same length as ``requests``) are logged with each request hash.
    """
    sem = asyncio.Semaphore(settings()["llm"].get("max_concurrency", 4))
    ids = list(item_ids) if item_ids is not None else [None] * len(requests)
    if len(ids) != len(requests):
        raise ValueError("item_ids must have the same length as requests")

    async def one(client: httpx.AsyncClient, s: str, u: str, iid: Optional[str]) -> LLMResponse | Exception:
        async with sem:
            try:
                return await _acomplete(client, s, u, prompt_version, model, provider, tag, iid, cache_only)
            except Exception as e:  # noqa: BLE001
                return e

    async def run() -> list[LLMResponse | Exception]:
        async with httpx.AsyncClient() as client:
            return await asyncio.gather(*(one(client, s, u, i) for (s, u), i in zip(requests, ids)))
    return asyncio.run(run())
