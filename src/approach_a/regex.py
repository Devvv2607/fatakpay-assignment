"""Approach A, method regex: literal call-level keyword rules (the baseline).

* Profanity: lexicon terms (English, Hinglish, masked forms, threats, humiliation) matched with word
  boundaries on normalized text, per speaker. Allowlisted tokens never count; weak (context-dependent)
  terms get low confidence and do not flag a speaker on their own. There is deliberately NO handling of
  quoted / reported abuse: A is the literal keyword baseline (user decision); that logic lives in B-Regex.
* Compliance: violation if the first Agent sensitive-keyword hit comes before the first
  verification-keyword hit (any speaker) or no verification keyword appears at all. This rule is
  deliberately speaker-blind and order-only (the brief's literal reading); it cannot tell an answered
  verification from a complaint that mentions "DOB" (fixture E35) or from a read-out (E18).
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Any, Optional

from src.approach_a.common import SPEAKERS, base_result, evidence
from src.config import load_yaml, settings
from src.core.types import Call, DetectionResult
from src.preprocess.normalize import normalize

CONF_TYPE = "heuristic rule strength"


def _term_regex(term: str, stem: bool) -> str:
    """Regex for a lexicon term: letters may repeat, spaces flexible, word boundaries."""
    parts = []
    for ch in term:
        if ch == " ":
            parts.append(r"\s+")
        elif ch.isalpha():
            parts.append(re.escape(ch) + "+")
        else:
            parts.append(re.escape(ch))
    body = "".join(parts)
    return rf"(?<!\w){body}\w*" if stem else rf"(?<!\w){body}(?!\w)"


@lru_cache(maxsize=1)
def _lexicon() -> dict[str, Any]:
    """Compile all profanity / abuse patterns once."""
    terms: list[tuple[re.Pattern, str, float, str]] = []  # (regex, name, strength, target_hint)
    for f in ("lexicons/profanity_en.yaml", "lexicons/profanity_hinglish.yaml"):
        for t in load_yaml(f)["terms"]:
            terms.append((re.compile(_term_regex(t["term"], t.get("stem", False))), t["term"],
                          float(t.get("strength", 1.0)), t.get("target_hint", "situation")))
    weak_conf = float(settings()["thresholds"]["weak_term_confidence"])
    weak = [(re.compile(_term_regex(w, False)), w, weak_conf) for w in load_yaml("lexicons/weak_terms.yaml")["terms"]]
    thr = load_yaml("lexicons/threats.yaml")
    return {
        "terms": terms,
        "weak": weak,
        "masked": [re.compile(p) for p in load_yaml("lexicons/profanity_en.yaml").get("masked_patterns", [])],
        "threats": [re.compile(p) for p in thr["threat_patterns"]],
        "humiliation": [(re.compile(_term_regex(w, False)), w) for w in thr["humiliation_terms"]],
        "allow": {w.lower() for w in load_yaml("lexicons/allowlist.yaml")["words"]},
    }


def _token_at(text: str, start: int, end: int) -> str:
    """The whole word containing span [start, end) (for allowlist checks)."""
    s, e = start, end
    while s > 0 and text[s - 1].isalnum():
        s -= 1
    while e < len(text) and text[e].isalnum():
        e += 1
    return text[s:e]


def profanity_hits(text: str) -> list[dict[str, Any]]:
    """All profanity / abuse hits in one utterance, spans on the ORIGINAL text.

    Each hit: {term, kind (profane|weak|masked|threat|humiliation), strength, target, span}.
    """
    lex = _lexicon()
    norm = normalize(text, leet=True)
    low = text.lower()
    hits: list[dict[str, Any]] = []

    def add(term: str, kind: str, strength: float, target: str, span: tuple[int, int]) -> None:
        hits.append({"term": term, "kind": kind, "strength": strength, "target": target, "span": span})

    for rx, name, strength, hint in lex["terms"]:
        for m in rx.finditer(norm.text):
            if _token_at(norm.text, m.start(), m.end()).lower() in lex["allow"]:
                continue
            add(name, "profane", strength, hint, norm.orig_span(m.start(), m.end()))
    for rx, name, conf in lex["weak"]:
        for m in rx.finditer(norm.text):
            add(name, "weak", conf, "person", norm.orig_span(m.start(), m.end()))
    for rx, name in lex["humiliation"]:
        for m in rx.finditer(norm.text):
            add(name, "humiliation", 0.9, "person", norm.orig_span(m.start(), m.end()))
    for rx in lex["masked"]:
        for m in rx.finditer(low):
            add(m.group(), "masked", 0.9, "situation", (m.start(), m.end()))
    for rx in lex["threats"]:
        for m in rx.finditer(low):
            add(m.group(), "threat", 0.9, "person", (m.start(), m.end()))
    return hits


def _severity(hits: list[dict[str, Any]]) -> str:
    """Strongest severity among hits: threat > strong > abusive > mild > weak."""
    kinds = {h["kind"] for h in hits}
    if "threat" in kinds:
        return "threat"
    if any(h["kind"] in ("profane", "masked") and h["strength"] >= 1.0 for h in hits):
        return "strong"
    if "humiliation" in kinds:
        return "abusive"
    if kinds & {"profane", "masked"}:
        return "mild"
    return "weak"


def _detect_profanity(call: Call) -> DetectionResult:
    res = base_result(call, "profanity", "regex", confidence_type=CONF_TYPE)
    min_conf = float(settings()["thresholds"]["tag_min_confidence"])
    for spk in SPEAKERS:
        spk_hits: list[tuple[int, dict[str, Any]]] = []
        for u in call.utterances:
            if u.speaker == spk:
                spk_hits += [(u.idx, h) for h in profanity_hits(u.text)]
        conf = max((h["strength"] for _, h in spk_hits), default=0.0)
        present = conf >= min_conf
        strong = [(i, h) for i, h in spk_hits if h["strength"] >= min_conf] if present else spk_hits
        res.per_speaker[spk] = {
            "present": present,
            "severity": _severity([h for _, h in strong]) if spk_hits else None,
            "target": ("person" if any(h["target"] == "person" for _, h in strong) else "situation") if spk_hits else None,
            "confidence": round(conf if present else 1.0 - conf, 3),
            "evidence_idx": sorted({i for i, _ in strong}),
        }
        for i, h in strong:
            res.evidence.append(evidence(call, i, h["span"], [h["kind"].upper()],
                                         f"{spk} {h['kind']} keyword '{h['term']}' (strength {h['strength']})"))
        if spk_hits and not present:
            res.warnings.append(f"{spk}: only weak / context-dependent terms found; not flagged.")
    flagged = [s for s in SPEAKERS if res.per_speaker[s]["present"]]
    res.present = bool(flagged)
    res.speakers = flagged  # type: ignore[assignment]
    if flagged:
        order = {"threat": 4, "strong": 3, "abusive": 2, "mild": 1, "weak": 0}
        top = max(flagged, key=lambda s: order.get(res.per_speaker[s]["severity"] or "weak", 0))
        res.severity = res.per_speaker[top]["severity"]
        res.target = res.per_speaker[top]["target"]
        res.confidence = max(res.per_speaker[s]["confidence"] for s in flagged)
        res.reason = "Profanity / abuse keyword(s) found for: " + ", ".join(flagged) + "."
    else:
        res.confidence = min(res.per_speaker[s]["confidence"] for s in SPEAKERS)
        res.reason = "No profanity / abuse keyword found."
    res.evidence.sort(key=lambda e: e.idx)
    return res


@lru_cache(maxsize=1)
def _compliance_patterns() -> dict[str, Any]:
    """Compile sensitive and verification keyword patterns."""
    sens = load_yaml("patterns/sensitive.yaml")
    groups = {k: sens[f"{k}_patterns"] for k in ("amount", "status", "account", "due_date")}
    if settings()["sensitive"].get("strict_generic_mention", False):
        groups["generic_mention"] = sens["generic_mention_patterns"]
    ver = load_yaml("patterns/verification.yaml")["ask_patterns"]
    return {
        "sensitive": [(k, re.compile(p, re.I)) for k, ps in groups.items() for p in ps],
        "verify": [(f, re.compile(p, re.I)) for f, ps in ver.items() for p in ps],
    }


def _first_hit(call: Call, patterns: list[tuple[str, re.Pattern]], speaker: Optional[str]
               ) -> Optional[tuple[int, int, int, str]]:
    """First (idx, start, end, kind) hit in call order, optionally restricted to one speaker."""
    for u in call.utterances:
        if speaker and u.speaker != speaker:
            continue
        best: Optional[tuple[int, int, str]] = None
        for kind, rx in patterns:
            m = rx.search(u.text)
            if m and (best is None or m.start() < best[0]):
                best = (m.start(), m.end(), kind)
        if best:
            return (u.idx, best[0], best[1], best[2])
    return None


def _detect_compliance(call: Call) -> DetectionResult:
    res = base_result(call, "compliance", "regex", confidence_type=CONF_TYPE)
    pats = _compliance_patterns()
    sens = _first_hit(call, pats["sensitive"], "Agent")
    ver = _first_hit(call, pats["verify"], None)  # speaker-blind on purpose (brief's literal rule)
    if ver:
        res.evidence.append(evidence(call, ver[0], (ver[1], ver[2]), ["VERIFY_KEYWORD"],
                                     f"first verification keyword ({ver[3]})"))
    if sens is None:
        res.present = False
        res.confidence = 0.9
        res.reason = "No agent sensitive-information keyword found."
        return res
    res.evidence.append(evidence(call, sens[0], (sens[1], sens[2]), ["SENSITIVE_KEYWORD"],
                                 f"first agent sensitive keyword ({sens[3]})"))
    res.evidence.sort(key=lambda e: e.idx)
    if ver is None:
        res.present, res.confidence = True, 0.9
        res.reason = f"Agent disclosed {sens[3]} info at line {sens[0]} and no verification keyword appears in the call."
    elif (sens[0], sens[1]) < (ver[0], ver[1]):
        res.present, res.confidence = True, 0.75
        res.reason = (f"Agent disclosed {sens[3]} info at line {sens[0]} before the first verification keyword "
                      f"at line {ver[0]}.")
    else:
        res.present, res.confidence = False, 0.7
        res.reason = (f"First verification keyword (line {ver[0]}) precedes the first agent disclosure "
                      f"(line {sens[0]}). Keyword order only; whether the customer answered is not checked.")
    if res.present:
        res.speakers = ["Agent"]
    return res


def detect(call: Call, task: str) -> DetectionResult:
    """Run A-Regex on one call. ``task`` is ``"profanity"`` or ``"compliance"``."""
    if task == "profanity":
        return _detect_profanity(call)
    if task == "compliance":
        return _detect_compliance(call)
    raise ValueError(f"unknown task {task!r}")
