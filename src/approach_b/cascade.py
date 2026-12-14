"""B-Cascade: regex -> ML -> LLM (Layer 4, approach B).

1. B-Regex runs first; its confident tags (confidence >= ``regex_keep``, default 0.8) are kept as final.
2. B-ML tags every utterance; ML tags are used for (idx, label) pairs not already fixed by a confident regex tag.
3. Utterances whose ML probability for ANY tag falls inside ``llm_band`` (default ``settings.cascade.llm_band``)
   are uncertain: the whole call is sent to B-LLM for context, but LLM tags are accepted only on those indices,
   where they replace the ML tags (confident regex tags still stand).
4. Optional ``abstain_band``: an uncertain utterance whose ML max-probability lies in it adds a
   "needs human review" warning.
5. If the LLM is unavailable (no key / provider down) the ML tags are kept and ``degraded=True``.
6. The LLM request is byte-identical to the B-LLM tagger's whole-call request (same model / prompt / masked
   transcript -> same cache key), so the cascade reuses cached B-LLM responses. With ``cache_only=True`` a cache
   miss counts as "LLM unavailable" (degraded) and no request is sent.
"""
from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from src.approach_b.taggers import llm_tagger, ml_tagger, regex_tagger
from src.config import settings
from src.core.types import Call, Tag
from src.llm.client import LLMUnavailable

REGEX_KEEP = 0.8


def tag(call: Call, llm_band: Sequence[float] | None = None, abstain_band: Sequence[float] | None = None,
        regex_keep: float = REGEX_KEEP, ml_model: ml_tagger.BMLModel | None = None,
        use_llm: bool = True, model: str | None = None,
        cache_only: bool = False) -> tuple[list[Tag], dict[str, Any]]:
    """Run the cascade on one call.

    Args:
        call: the call.
        llm_band: [lo, hi] ML probability band sent to the LLM (default from settings; sweepable).
        abstain_band: [lo, hi] band that triggers a "needs human review" warning (default from settings).
        regex_keep: regex tags at or above this confidence are final.
        ml_model: a fitted B-ML model (default: the saved model).
        use_llm: set False to skip the LLM stage entirely (counts as not degraded).
        model: LLM model override (same resolution as B-LLM).
        cache_only: only reuse cached B-LLM responses; a miss -> degraded, no request.

    Returns:
        (tags, info). info: frac_to_llm, n_to_llm, llm_idx, degraded, warnings, plus LLM usage fields.
    """
    cfg = settings()["cascade"]
    band = list(llm_band if llm_band is not None else cfg["llm_band"])
    abstain = abstain_band if abstain_band is not None else cfg.get("abstain_band")
    info: dict[str, Any] = {"degraded": False, "warnings": [], "frac_to_llm": 0.0, "n_to_llm": 0, "llm_idx": [],
                            "model": None, "prompt_version": None, "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0,
                            "latency_ms_llm": 0.0, "chunked": False, "llm_band": band}
    n = len(call.utterances)
    if n == 0:
        return [], info

    regex_tags = regex_tagger.tag(call)
    fixed = [t for t in regex_tags if t.confidence >= regex_keep]
    fixed_keys = {(t.idx, t.label.value) for t in fixed}

    ml_tags, probs = ml_tagger.tag(call, return_probs=True, model=ml_model)
    ml_keep = [t for t in ml_tags if (t.idx, t.label.value) not in fixed_keys]
    info["probs"] = probs

    uncertain = sorted(i for i, p in enumerate(probs) if any(band[0] <= v <= band[1] for v in p.values()))
    if abstain:
        for i in uncertain:
            if any(abstain[0] <= v <= abstain[1] for v in probs[i].values()):
                info["warnings"].append(f"Line {i}: ML probability in abstain band; needs human review.")
    info["llm_idx"] = uncertain
    info["n_to_llm"] = len(uncertain)
    info["frac_to_llm"] = len(uncertain) / n

    if not uncertain or not use_llm:
        return fixed + ml_keep, info

    try:
        kw: dict[str, Any] = {"cache_only": True} if cache_only else {}
        llm_tags, linfo = llm_tagger.tag(call, only_idx=set(uncertain), model=model, **kw)
    except LLMUnavailable as e:
        info["degraded"] = True
        info["warnings"].append(f"LLM unavailable ({e}); cascade kept ML tags for {len(uncertain)} uncertain line(s).")
        return fixed + ml_keep, info
    for k in ("model", "prompt_version", "tokens_in", "tokens_out", "cost_usd", "chunked"):
        info[k] = linfo.get(k, info[k])
    info["latency_ms_llm"] = linfo.get("latency_ms", 0.0)
    info["warnings"] += linfo.get("warnings", [])
    unc = set(uncertain)
    final = fixed + [t for t in ml_keep if t.idx not in unc]
    final += [t for t in llm_tags if t.idx in unc and (t.idx, t.label.value) not in fixed_keys]
    return final, info
