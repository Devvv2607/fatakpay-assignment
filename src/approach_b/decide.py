"""Layer 3: deterministic call-level decisions from utterance tags.

* ``decide_profanity``: per-speaker aggregation of PROFANE / ABUSE_THREAT tags.
* ``decide_compliance``: the verification state machine (section 2 Layer 3, section 3.1,
  plan addendum A2/A3 and user decisions 1, 4, 6).

Both are pure functions of (call, tags, settings), so every rule is unit-testable and
every decision is auditable via evidence and the state trace.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Optional

from src.config import settings
from src.core.types import Call, Evidence, StateStep, Tag, TagLabel, Utterance

UNVERIFIED, VERIFYING, VERIFIED = "UNVERIFIED", "VERIFYING", "VERIFIED"

# Which speaker may carry which tag. Tags on the wrong speaker are dropped (with a note):
# this is what stops a customer complaint like "you didn't ask for any ID" from counting
# as verification (A2 / E35) and a customer-spoken "4412" from counting as disclosure (decision 6).
ALLOWED_SPEAKERS: dict[TagLabel, set[str]] = {
    TagLabel.SENSITIVE: {"Agent"},
    TagLabel.VERIFY_ASK: {"Agent"},
    TagLabel.READOUT_CONFIRM: {"Agent"},
    TagLabel.SAFE_DEFLECT: {"Agent"},
    TagLabel.VERIFY_GIVEN: {"Customer"},
    TagLabel.NAME_CONFIRMED: {"Customer"},
    TagLabel.IDENTITY_UNCONFIRMED: {"Customer"},
    TagLabel.VERIFY_FAILED: {"Agent", "Customer"},
    TagLabel.THIRD_PARTY: {"Agent", "Customer"},
    TagLabel.PROFANE: {"Agent", "Customer"},
    TagLabel.ABUSE_THREAT: {"Agent", "Customer"},
    TagLabel.REPORTED_ABUSE: {"Agent", "Customer"},
}


def fmt_time(t: float) -> str:
    """Seconds -> mm:ss."""
    return f"{int(t // 60):02d}:{int(t % 60):02d}"


def _evidence(u: Utterance, tags: list[Tag], reason: str, span: Optional[tuple[int, int]] = None) -> Evidence:
    """Build an Evidence item from an utterance and the tags that justify it."""
    return Evidence(idx=u.idx, speaker=u.speaker, stime=u.stime, etime=u.etime, text=u.text,
                    span=span, tags=sorted({t.label.value for t in tags}), reason=reason)


def _filter_tags(call: Call, tags: list[Tag], min_conf: float) -> tuple[dict[int, list[Tag]], list[str]]:
    """Drop low-confidence tags and tags on the wrong speaker; group the rest by utterance idx."""
    by_idx: dict[int, list[Tag]] = defaultdict(list)
    notes: list[str] = []
    n = len(call.utterances)
    for t in tags:
        if not 0 <= t.idx < n:
            notes.append(f"Dropped {t.label.value} tag with out-of-range idx {t.idx}.")
            continue
        if t.confidence < min_conf:
            continue
        spk = call.utterances[t.idx].speaker
        if spk not in ALLOWED_SPEAKERS[t.label]:
            if spk != "Unknown":
                notes.append(f"Ignored {t.label.value} on {spk} line {t.idx} (not allowed for that speaker).")
            continue
        by_idx[t.idx].append(t)
    return by_idx, notes


# --------------------------------------------------------------------------- profanity

@dataclass
class SpeakerProfanity:
    """Profanity decision for one speaker."""

    present: bool = False
    severity: Optional[str] = None  # profane | threat | both
    target: Optional[str] = None  # person | situation | unspecified
    confidence: float = 0.0
    evidence: list[Evidence] = field(default_factory=list)
    masked: bool = False


def _overlaps(a: Optional[tuple[int, int]], b: Optional[tuple[int, int]]) -> bool:
    """True if two spans overlap; a missing span overlaps everything."""
    if a is None or b is None:
        return True
    return a[0] < b[1] and b[0] < a[1]


def decide_profanity(call: Call, tags: list[Tag], cfg: Optional[dict[str, Any]] = None) -> dict[str, SpeakerProfanity]:
    """Flag each speaker who has any PROFANE / ABUSE_THREAT tag above threshold.

    A PROFANE / ABUSE_THREAT span that overlaps a REPORTED_ABUSE span on the same line is
    dropped (quoting abuse is not committing it).
    """
    cfg = cfg or settings()
    min_conf = cfg["thresholds"]["tag_min_confidence"]
    by_idx, _ = _filter_tags(call, tags, min_conf)
    out = {"Agent": SpeakerProfanity(), "Customer": SpeakerProfanity()}
    kinds: dict[str, set[str]] = {"Agent": set(), "Customer": set()}
    targets: dict[str, set[str]] = {"Agent": set(), "Customer": set()}
    for idx in sorted(by_idx):
        u = call.utterances[idx]
        if u.speaker not in out:
            continue
        line = by_idx[idx]
        reported = [t for t in line if t.label == TagLabel.REPORTED_ABUSE]
        hits = [t for t in line if t.label in (TagLabel.PROFANE, TagLabel.ABUSE_THREAT)
                and not any(_overlaps(t.span, r.span) for r in reported)]
        if not hits:
            continue
        sp = out[u.speaker]
        sp.present = True
        sp.confidence = max(sp.confidence, *(t.confidence for t in hits))
        sp.masked = sp.masked or any(t.attrs.get("masked") for t in hits)
        for t in hits:
            kinds[u.speaker].add("threat" if t.label == TagLabel.ABUSE_THREAT else "profane")
            targets[u.speaker].add(t.attrs.get("target", "unspecified"))
        reason = "; ".join(t.reason or t.label.value for t in hits)
        sp.evidence.append(_evidence(u, hits, reason, hits[0].span))
    for spk, sp in out.items():
        if sp.present:
            k = kinds[spk]
            sp.severity = "both" if len(k) == 2 else next(iter(k))
            tg = targets[spk]
            sp.target = "person" if "person" in tg else ("situation" if "situation" in tg else "unspecified")
    return out


# --------------------------------------------------------------------------- compliance

@dataclass
class ComplianceDecision:
    """Output of the compliance state machine."""

    present: bool
    violations: list[Evidence]
    state_trace: list[StateStep]
    verified_at: Optional[int]
    first_disclosure: Optional[int]
    reason: str
    notes: list[str]
    flags: list[str] = field(default_factory=list)  # e.g. "unknown_factor", for error analysis


def factor_accepted(factor: Optional[str], cfg: dict[str, Any]) -> bool:
    """Is this identity factor enough to verify under the current flags?"""
    v = cfg["verification"]
    if factor in (None, "", "unspecified"):
        return True  # tagger could not name the factor; one answered ask is enough (stated assumption)
    if factor == "address_city":
        return bool(v.get("accept_address_city") or v.get("accept_partial_verification"))
    if factor in v["partial_factors"]:
        return bool(v.get("accept_partial_verification"))
    return factor in v["valid_factors"]


def decide_compliance(call: Call, tags: list[Tag], cfg: Optional[dict[str, Any]] = None) -> ComplianceDecision:
    """Run the verification state machine over utterances (time order) and spans (char order).

    Rules:
      * UNVERIFIED -> VERIFYING on agent VERIFY_ASK.
      * Customer VERIFY_GIVEN (accepted factor, identity not blocked, not an answer to a read-out)
        is pending until the next agent turn; it becomes VERIFIED unless that turn has VERIFY_FAILED.
      * VERIFY_FAILED, THIRD_PARTY -> UNVERIFIED. THIRD_PARTY blocks verification until NAME_CONFIRMED.
      * IDENTITY_UNCONFIRMED (evasive reply) does not verify, but does NOT block: a knowledge factor
        answered later still verifies (user override of A3, fixtures E36 / E36b).
      * A factor the tagger could not name is accepted, with a warning flag ``unknown_factor``.
      * READOUT_CONFIRM: the customer's "yes" to a read-out never verifies (PII-exposure note).
      * Any agent SENSITIVE span while not VERIFIED is a violation; once violated, always violated.
      * Generic loan-type mentions (SENSITIVE with attrs.generic) count only if ``strict_generic_mention``.
    """
    cfg = cfg or settings()
    min_conf = cfg["thresholds"]["tag_min_confidence"]
    strict_generic = cfg["sensitive"]["strict_generic_mention"]
    by_idx, notes = _filter_tags(call, tags, min_conf)

    state = UNVERIFIED
    pending_factor: Optional[str] = None
    pending_idx: Optional[int] = None
    asked_factor: Optional[str] = None
    readout_pending = False
    blocked = False
    flags: list[str] = []
    verified_at: Optional[int] = None
    first_disclosure: Optional[int] = None
    violations: list[Evidence] = []
    trace: list[StateStep] = []

    def move(new: str, u: Utterance, event: str) -> None:
        nonlocal state
        state = new
        trace.append(StateStep(idx=u.idx, stime=u.stime, state=new, event=event))

    if call.utterances:
        trace.append(StateStep(idx=0, stime=call.utterances[0].stime, state=UNVERIFIED, event="start"))

    for u in call.utterances:
        if u.speaker == "Unknown":
            continue
        line = sorted(by_idx.get(u.idx, []), key=lambda t: (t.span[0] if t.span else 0))
        labels = {t.label for t in line}

        # Resolve a pending answer at the next agent turn.
        if u.speaker == "Agent" and pending_factor is not None:
            if TagLabel.VERIFY_FAILED not in labels:
                move(VERIFIED, u, f"answer at line {pending_idx} accepted ({pending_factor})")
                verified_at = pending_idx
                pending_factor = pending_idx = None

        for t in line:
            L = t.label
            if L == TagLabel.VERIFY_ASK:
                asked_factor = t.attrs.get("factor", asked_factor)
                readout_pending = False
                if state == UNVERIFIED:
                    move(VERIFYING, u, f"agent asks for {asked_factor or 'identity factor'}")
            elif L == TagLabel.READOUT_CONFIRM:
                readout_pending = True
                notes.append(f"Line {u.idx}: agent read out customer details for confirmation (PII exposure).")
                if state == UNVERIFIED:
                    move(VERIFYING, u, "agent reads out details (read-out confirmation)")
            elif L == TagLabel.VERIFY_GIVEN:
                factor = t.attrs.get("factor") or asked_factor
                if blocked:
                    notes.append(f"Line {u.idx}: factor given but identity not confirmed / third party; not verification.")
                elif readout_pending:
                    notes.append(f"Line {u.idx}: customer only confirmed a read-out; not verification.")
                elif not factor_accepted(factor, cfg):
                    notes.append(f"Line {u.idx}: partial factor '{factor}' not accepted.")
                elif state != VERIFIED:
                    if factor in (None, "", "unspecified"):
                        notes.append(f"Line {u.idx}: identity factor not identified; accepted (unknown_factor).")
                        if "unknown_factor" not in flags:
                            flags.append("unknown_factor")
                    pending_factor, pending_idx = factor or "unspecified", u.idx
                    if state == UNVERIFIED:
                        move(VERIFYING, u, "customer volunteers identity factor")
            elif L == TagLabel.VERIFY_FAILED:
                pending_factor = pending_idx = None
                if state != UNVERIFIED:
                    move(UNVERIFIED, u, "verification failed / refused")
            elif L == TagLabel.THIRD_PARTY:
                blocked = True
                pending_factor = pending_idx = None
                if state != UNVERIFIED:
                    move(UNVERIFIED, u, "third party / transfer: verification reset")
                else:
                    trace.append(StateStep(idx=u.idx, stime=u.stime, state=state, event="third party on the line"))
            elif L == TagLabel.IDENTITY_UNCONFIRMED:
                notes.append(f"Line {u.idx}: evasive reply; identity not confirmed (needs a knowledge factor).")
            elif L == TagLabel.NAME_CONFIRMED:
                blocked = False
            elif L == TagLabel.SENSITIVE:
                if t.attrs.get("generic") and not strict_generic:
                    continue
                if first_disclosure is None:
                    first_disclosure = u.idx
                if state != VERIFIED:
                    what = t.reason or "customer-specific financial information"
                    violations.append(_evidence(u, [t], f"{what} disclosed while {state}", t.span))
        if u.speaker == "Customer":
            readout_pending = False  # the customer's reply to a read-out has been consumed

    present = bool(violations)
    utts = call.utterances
    if present:
        v0 = violations[0]
        reason = f"First disclosure at {fmt_time(v0.stime)} (line {v0.idx}) before verification."
    elif first_disclosure is not None:
        reason = (f"Verified at {fmt_time(utts[verified_at].stime)} (line {verified_at}); "
                  f"first disclosure at {fmt_time(utts[first_disclosure].stime)} (line {first_disclosure}).")
    else:
        reason = "No agent disclosures of customer-specific financial information found."
    return ComplianceDecision(present, violations, trace, verified_at, first_disclosure, reason, notes, flags)
