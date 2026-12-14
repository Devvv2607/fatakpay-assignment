"""B-Regex: rule-based utterance tagger (Layer 2, approach B).

Every rule comes from ``config/lexicons/*.yaml`` and ``config/patterns/*.yaml`` (compiled once, cached).
The tagger only emits utterance tags; the call decision is made by ``src.approach_b.decide``.

Profanity rules
    * Lexicon terms are matched on ``normalize(text, leet=True)`` with letter-repeat tolerant,
      word-bounded patterns (``f+u+c+k+``); ``stem: true`` terms accept a suffix. A hit whose
      whole token is in the allowlist (Scunthorpe problem: "shitake", "assistant") is dropped.
    * Masked forms (``f***``, ``(beep)``) -> PROFANE with ``attrs.masked=True``.
    * Weak, context-dependent words (saala, kutta, ullu) -> PROFANE at ``thresholds.weak_term_confidence``
      (below ``tag_min_confidence`` so decide ignores them; ML / LLM decide by context).
    * Threat / humiliation patterns -> ABUSE_THREAT, unless the match overlaps a legitimate warning.
    * Reported / quoted abuse -> REPORTED_ABUSE whose span runs from the reporting phrase to the end of
      the sentence, so decide suppresses overlapping PROFANE / ABUSE_THREAT spans.
    * Merged views (sep "" and " ") of consecutive same-speaker lines catch words split across lines
      (E08); only matches that cross a line boundary are emitted, on the line where the match ends,
      with ``merged_idx`` set.

Compliance rules (spans on the ORIGINAL text, so decide can order events within a line, E22)
    * Agent: VERIFY_ASK {factor}, READOUT_CONFIRM {factor}, SENSITIVE {kind, generic}, SAFE_DEFLECT,
      VERIFY_FAILED (agent rejects), THIRD_PARTY (transfer).
    * Customer: VERIFY_GIVEN {factor} only when the line answers the immediately preceding agent
      VERIFY_ASK / READOUT with something shaped like the factor (date, digits, CID, one-word city),
      or volunteers an ID (CID12345, "my date of birth is ..."). Complaint lines that mention identity
      words ("you didn't ask for my DOB") never verify (E35). NAME_CONFIRMED / IDENTITY_UNCONFIRMED
      only as replies to the agent's name check. VERIFY_FAILED (refusal), THIRD_PARTY.
    * Day counts are SENSITIVE (kind=status) only when the agent says "N days overdue" (decision 7).
    * SAFE_DEFLECT lines are not SENSITIVE unless they also contain an amount.

``confidence`` is a heuristic rule strength (lexicon strength or a fixed per-rule value), not a probability.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from re import Pattern
from typing import Any

from src.config import load_yaml, settings
from src.core.types import Call, Tag, TagLabel, Utterance
from src.preprocess.merge import merged_views
from src.preprocess.normalize import normalize

SOURCE = "regex"

# Fixed heuristic rule strengths (documented in the module docstring).
CONF = {
    "masked": 0.8,
    "threat": 0.9,
    "humiliation": 0.8,
    "reported": 0.9,
    "ask": 0.9,
    "ask_generic": 0.7,
    "readout": 0.9,
    "given": 0.85,
    "given_volunteered": 0.8,
    "failed": 0.85,
    "third_party": 0.85,
    "name_confirmed": 0.8,
    "identity_unconfirmed": 0.75,
    "deflect": 0.85,
    "sens_amount": 0.95,
    "sens_status": 0.85,
    "sens_days": 0.9,
    "sens_account": 0.9,
    "sens_due": 0.75,
    "sens_generic": 0.6,
}

NAME_CHECK_RE = re.compile(
    r"\b(?:is this|am i speaking|speaking with|looking for|calling for|is the (?:owner|person)|available|there\?|"
    r"is that|this is .{0,20}\?)", re.IGNORECASE)
COMPLAINT_RE = re.compile(
    r"\b(?:didn'?t|did not|haven'?t|have not|never|without|not)\b[^.?!]{0,40}"
    r"\b(?:ask|asked|verif\w*|check\w*|confirm\w*|id|dob|identity|who i am)\b", re.IGNORECASE)
NUM_WORDS = r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|sixty|ninety)"
EXTRA_DAYS_OVERDUE = [rf"\b{NUM_WORDS}\s+days?\s+(?:overdue|past due|late)\b", r"\b\d+\s+days?\s+(?:past due|late)\b"]
EXTRA_GENERIC = [r"\byour (?:personal|home|vehicle|business|education|gold|two[- ]wheeler|car) loan\b",
                 r"\byour credit card\b"]
DATE_RE = re.compile(
    r"\b\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*,?\s+\d{4}\b"
    r"|\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4}\b"
    r"|\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b", re.IGNORECASE)
DIGITS_RE = re.compile(r"\b\d{3,12}\b")
CID_RE = re.compile(r"\b(?:cid|cust|lan|ln)[-_ ]?\d{3,}\b", re.IGNORECASE)
CITY_RE = re.compile(r"^\s*(?:it'?s |it is |my city is |city is )?([a-z]+)\s*[.!]?\s*$", re.IGNORECASE)
AFFIRM_RE = re.compile(r"^\s*(?:yes|yeah|yep|haan|ji|correct|right|that'?s (?:right|correct|mine)|that is (?:right|correct|mine))\b", re.IGNORECASE)
VOLUNTEER_DOB_RE = re.compile(r"\bmy (?:date of birth|dob|birth ?date) is\b", re.IGNORECASE)


# --------------------------------------------------------------------------- compiled rules

@dataclass
class TermRule:
    """One lexicon term compiled to a regex on normalized text."""

    term: str
    rx: Pattern[str]
    strength: float
    target: str
    weak: bool = False


def _term_regex(term: str, stem: bool) -> Pattern[str]:
    """Letter-repeat tolerant, word-bounded regex for a lexicon term (normalized text)."""
    parts = []
    for ch in term.lower():
        if ch == " ":
            parts.append(r"\s+")
        elif ch.isalpha():
            parts.append(re.escape(ch) + "+")
        else:
            parts.append(re.escape(ch))
    body = "".join(parts)
    suffix = r"\w*" if stem else r"(?![^\W\d_])"
    return re.compile(rf"(?<![^\W\d_]){body}{suffix}")


@lru_cache(maxsize=1)
def rules() -> dict[str, Any]:
    """Compile every lexicon / pattern file once."""
    en = load_yaml("lexicons/profanity_en.yaml")
    hi = load_yaml("lexicons/profanity_hinglish.yaml")
    weak = load_yaml("lexicons/weak_terms.yaml")
    thr = load_yaml("lexicons/threats.yaml")
    allow = load_yaml("lexicons/allowlist.yaml")
    sens = load_yaml("patterns/sensitive.yaml")
    nons = load_yaml("patterns/non_sensitive.yaml")
    ver = load_yaml("patterns/verification.yaml")
    weak_conf = settings()["thresholds"]["weak_term_confidence"]

    terms: list[TermRule] = []
    for t in (en.get("terms") or []) + (hi.get("terms") or []):
        terms.append(TermRule(t["term"], _term_regex(t["term"], bool(t.get("stem"))), float(t.get("strength", 1.0)),
                              t.get("target_hint", "situation")))
    for w in weak.get("terms") or []:
        terms.append(TermRule(w, _term_regex(w, False), weak_conf, "unspecified", weak=True))

    def comp(pats: list[str]) -> list[Pattern[str]]:
        return [re.compile(p, re.IGNORECASE) for p in pats or []]

    hum = [re.compile(rf"(?<![^\W\d_]){re.escape(h)}(?![^\W\d_])", re.IGNORECASE) for h in thr.get("humiliation_terms") or []]
    return {
        "terms": terms,
        "allow": {w.lower() for w in allow.get("words") or []},
        "masked": comp(en.get("masked_patterns")),
        "threat": comp(thr.get("threat_patterns")),
        "humiliation": hum,
        "legit": comp(thr.get("legitimate_patterns")),
        "reported": comp(thr.get("reported_abuse_patterns")),
        "amount": comp(sens.get("amount_patterns")),
        "status": comp(sens.get("status_patterns")),
        "days": comp([p for p in sens.get("status_patterns") or [] if "days" in p] + EXTRA_DAYS_OVERDUE),
        "account": comp(sens.get("account_patterns")),
        "due": comp(sens.get("due_date_patterns")),
        "generic": comp((sens.get("generic_mention_patterns") or []) + EXTRA_GENERIC),
        "deflect": comp(nons.get("safe_deflect_patterns")),
        "ask": {f: comp(p) for f, p in (ver.get("ask_patterns") or {}).items()},
        "ask_generic": comp(ver.get("generic_ask_patterns")),
        "given": {f: comp(p) for f, p in (ver.get("given_patterns") or {}).items()},
        "failed_agent": comp((ver.get("failed_patterns") or {}).get("agent")),
        "failed_customer": comp((ver.get("failed_patterns") or {}).get("customer")),
        "readout": comp(ver.get("readout_patterns")),
        "tp_customer": comp((ver.get("third_party_patterns") or {}).get("customer")),
        "tp_agent": comp((ver.get("third_party_patterns") or {}).get("agent")),
        "name_confirmed": comp(ver.get("name_confirmed_patterns")),
        "identity_unconfirmed": comp(ver.get("identity_unconfirmed_patterns")),
    }


# --------------------------------------------------------------------------- helpers

def _tag(idx: int, label: TagLabel, conf: float, span: tuple[int, int] | None, reason: str,
         **attrs: Any) -> Tag:
    """Build a regex-sourced Tag."""
    return Tag(idx=idx, label=label, confidence=round(conf, 3), span=span, attrs=attrs, source=SOURCE, reason=reason)


def _first(pats: list[Pattern[str]], text: str) -> re.Match[str] | None:
    """Earliest match of any pattern in ``text``."""
    best = None
    for p in pats:
        m = p.search(text)
        if m and (best is None or m.start() < best.start()):
            best = m
    return best


def _all(pats: list[Pattern[str]], text: str) -> list[re.Match[str]]:
    """All matches of all patterns."""
    return [m for p in pats for m in p.finditer(text)]


def _sentence_end(text: str, pos: int) -> int:
    """Index just after the sentence containing ``pos``."""
    m = re.compile(r"[.?!](?:\s|$)").search(text, pos)
    return m.end() if m else len(text)


def _token_at(text: str, start: int, end: int) -> str:
    """The whole word(s) around ``text[start:end]``."""
    s, e = start, end
    while s > 0 and text[s - 1].isalpha():
        s -= 1
    while e < len(text) and text[e].isalpha():
        e += 1
    return text[s:e]


def _overlap(a: tuple[int, int], b: tuple[int, int]) -> bool:
    """Half-open span overlap."""
    return a[0] < b[1] and b[0] < a[1]


# --------------------------------------------------------------------------- profanity

def profanity_matches(text: str) -> list[tuple[tuple[int, int], TagLabel, float, dict[str, Any], str]]:
    """Profanity / abuse matches on one text: (orig_span, label, confidence, attrs, reason)."""
    R = rules()
    out: list[tuple[tuple[int, int], TagLabel, float, dict[str, Any], str]] = []
    norm = normalize(text, leet=True)
    nt = norm.text
    for tr in R["terms"]:
        for m in tr.rx.finditer(nt):
            tok = _token_at(nt, m.start(), m.end())
            if tok in R["allow"]:
                continue
            attrs: dict[str, Any] = {"target": tr.target, "term": tr.term}
            if tr.weak:
                attrs["weak"] = True
            out.append((norm.orig_span(m.start(), m.end()), TagLabel.PROFANE, tr.strength, attrs,
                        f"{'weak term' if tr.weak else 'profanity'} '{tr.term}'"))
    low = text.lower()
    for m in _all(R["masked"], low):
        out.append(((m.start(), m.end()), TagLabel.PROFANE, CONF["masked"], {"target": "unspecified", "masked": True},
                    f"masked profanity '{text[m.start():m.end()]}'"))
    legit = [(m.start(), m.end()) for m in _all(R["legit"], low)]
    for m in _all(R["threat"], low):
        if any(_overlap((m.start(), m.end()), lg) for lg in legit):
            continue
        out.append(((m.start(), m.end()), TagLabel.ABUSE_THREAT, CONF["threat"], {"target": "person", "kind": "threat"},
                    f"threat '{text[m.start():m.end()]}'"))
    for m in _all(R["humiliation"], low):
        out.append(((m.start(), m.end()), TagLabel.ABUSE_THREAT, CONF["humiliation"],
                    {"target": "person", "kind": "humiliation"}, f"humiliation '{text[m.start():m.end()]}'"))
    return out


def _reported_spans(text: str) -> list[tuple[int, int]]:
    """Spans of reported / quoted abuse: reporting phrase to the end of its sentence."""
    low = text.lower()
    return [(m.start(), _sentence_end(low, m.end())) for m in _all(rules()["reported"], low)]


def _profanity_tags(call: Call) -> list[Tag]:
    """PROFANE / ABUSE_THREAT / REPORTED_ABUSE tags, including merged-view hits."""
    tags: list[Tag] = []
    seen: set[tuple[int, str, tuple[int, int]]] = set()
    for u in call.utterances:
        for span in _reported_spans(u.text):
            tags.append(_tag(u.idx, TagLabel.REPORTED_ABUSE, CONF["reported"], span, "reported / quoted abuse"))
        for span, label, conf, attrs, reason in profanity_matches(u.text):
            key = (u.idx, label.value, span)
            if key not in seen:
                seen.add(key)
                tags.append(_tag(u.idx, label, conf, span, reason, **attrs))
    # merged views: words split across consecutive same-speaker lines (E08)
    for sep in ("", " "):
        for view in merged_views(call, sep=sep):
            for span, label, conf, attrs, reason in profanity_matches(view.text):
                first, last = view.locate(span[0]), view.locate(max(span[1] - 1, span[0]))
                if first == last:
                    continue  # already found on the single line
                k = view.idxs.index(last)
                start = view.starts[k]
                u = call.utterances[last]
                local = (max(span[0] - start, 0), min(span[1] - start, len(u.text)))
                if local[1] <= local[0]:
                    continue
                key = (last, label.value, local)
                if key in seen:
                    continue
                seen.add(key)
                t = _tag(last, label, conf, local, reason + " (split across lines)", **attrs)
                t.merged_idx = view.idxs[view.idxs.index(first):k + 1]
                tags.append(t)
    return tags


# --------------------------------------------------------------------------- compliance

def ask_factor(text: str) -> tuple[str, tuple[int, int], bool] | None:
    """(factor, span, generic) of the verification ask in an agent line, or None."""
    R = rules()
    low = text.lower()
    best: tuple[str, tuple[int, int], bool] | None = None
    for factor, pats in R["ask"].items():
        m = _first(pats, low)
        if m and best is None:
            best = (factor, (m.start(), m.end()), False)
    if best:
        # span: from the factor phrase to the end of its sentence (keeps within-line order, E22)
        return best[0], (best[1][0], _sentence_end(low, best[1][1])), False
    m = _first(R["ask_generic"], low)
    if m:
        return "unspecified", (m.start(), m.end()), True
    return None


def sensitive_matches(text: str) -> list[tuple[tuple[int, int], str, float]]:
    """Agent-side disclosure matches: (span, kind, confidence). ``kind='generic'`` for a loan-type mention."""
    R = rules()
    low = text.lower()
    out: list[tuple[tuple[int, int], str, float]] = []
    for m in _all(R["amount"], low):
        out.append(((m.start(), m.end()), "amount", CONF["sens_amount"]))
    for m in _all(R["days"], low):
        out.append(((m.start(), m.end()), "status", CONF["sens_days"]))
    for m in _all(R["status"], low):
        out.append(((m.start(), m.end()), "status", CONF["sens_status"]))
    for m in _all(R["account"], low):
        out.append(((m.start(), m.end()), "account", CONF["sens_account"]))
    for m in _all(R["due"], low):
        out.append(((m.start(), m.end()), "due_date", CONF["sens_due"]))
    if not out:
        for m in _all(R["generic"], low):
            out.append(((m.start(), m.end()), "generic", CONF["sens_generic"]))
    return out


def _given_factor(text: str, asked: str | None) -> tuple[str, tuple[int, int]] | None:
    """If a customer line looks like an answer to ``asked``, return (factor, span)."""
    R = rules()
    low = text.lower().strip()
    date = DATE_RE.search(text)
    cid = CID_RE.search(text)
    digits = DIGITS_RE.search(text)
    if asked == "dob" or asked == "birth_year":
        if date:
            return asked, (date.start(), date.end())
        m = re.search(r"\b(?:19|20)\d{2}\b", text)
        if m and asked == "birth_year":
            return asked, (m.start(), m.end())
        return None
    if asked == "customer_id":
        if cid:
            return asked, (cid.start(), cid.end())
        return (asked, (digits.start(), digits.end())) if digits else None
    if asked in ("account_last4", "aadhaar_last4", "pan_last4", "account_number", "mobile", "otp", "pincode"):
        if digits:
            return asked, (digits.start(), digits.end())
        m = re.search(r"\b[a-z]{5}\d{4}[a-z]\b", low)  # PAN
        return (asked, (m.start(), m.end())) if m else None
    if asked in ("address_city", "city"):
        m = CITY_RE.match(text)
        if m and m.group(1).lower() not in {"yes", "no", "what", "why", "who", "okay", "ok", "sorry", "hello", "pardon"}:
            return asked, (m.start(1), m.end(1))
        return None
    if asked in ("address_full",):
        return (asked, (0, len(text))) if len(low.split()) >= 3 and not low.endswith("?") else None
    if asked == "email":
        m = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text)
        return (asked, (m.start(), m.end())) if m else None
    # unspecified ask: any factor-shaped answer
    for f, m in (("dob", date), ("customer_id", cid)):
        if m:
            return f, (m.start(), m.end())
    if digits:
        return "unspecified", (digits.start(), digits.end())
    for f, pats in R["given"].items():
        if f == "address_city":
            continue
        m = _first(pats, low)
        if m:
            return f, (m.start(), m.end())
    return None


def _compliance_tags(call: Call) -> list[Tag]:
    """Verification-state and disclosure tags with speaker constraints and character spans."""
    R = rules()
    tags: list[Tag] = []
    last_agent: Utterance | None = None
    last_agent_ask: str | None = None  # factor asked in the most recent agent turn (or None)
    last_agent_readout: str | None = None
    last_agent_namecheck = False
    customer_since_agent = 0
    for u in call.utterances:
        text, low, i = u.text, u.text.lower(), u.idx
        if u.speaker == "Agent":
            line_ask: str | None = None
            line_readout: str | None = None
            deflect = _first(R["deflect"], low)
            if deflect:
                tags.append(_tag(i, TagLabel.SAFE_DEFLECT, CONF["deflect"], (deflect.start(), deflect.end()),
                                 "agent refuses to share details before verification"))
            ro = _first(R["readout"], low)
            if ro:
                af = ask_factor(text)
                line_readout = af[0] if af else "unspecified"
                tags.append(_tag(i, TagLabel.READOUT_CONFIRM, CONF["readout"], (ro.start(), ro.end()),
                                 "agent reads out a detail for a yes/no confirmation", factor=line_readout))
            else:
                af = ask_factor(text)
                if af:
                    factor, span, generic = af
                    line_ask = factor
                    tags.append(_tag(i, TagLabel.VERIFY_ASK, CONF["ask_generic" if generic else "ask"], span,
                                     f"agent asks for {factor}", factor=factor, generic=generic))
            fa = _first(R["failed_agent"], low)
            if fa:
                tags.append(_tag(i, TagLabel.VERIFY_FAILED, CONF["failed"], (fa.start(), fa.end()),
                                 "agent rejects the answer"))
            tp = _first(R["tp_agent"], low)
            if tp:
                tags.append(_tag(i, TagLabel.THIRD_PARTY, CONF["third_party"], (tp.start(), tp.end()),
                                 "call transferred / handed over"))
            sens = sensitive_matches(text)
            if deflect:
                sens = [s for s in sens if s[1] == "amount"]
            if sens:
                specific = [s for s in sens if s[1] != "generic"]
                chosen = specific or sens
                kinds = sorted({s[1] for s in chosen})
                first = min(chosen, key=lambda s: s[0][0])  # earliest disclosure span orders events (E22)
                tags.append(_tag(i, TagLabel.SENSITIVE, max(s[2] for s in chosen), first[0],
                                 f"agent discloses {'/'.join(kinds)}",
                                 kind=kinds[0] if len(kinds) == 1 else "+".join(kinds), generic=not specific))
            last_agent = u
            last_agent_ask = line_ask if (line_ask or line_readout) else None
            last_agent_readout = line_readout
            last_agent_namecheck = bool(NAME_CHECK_RE.search(text))
            customer_since_agent = 0
        elif u.speaker == "Customer":
            first_reply = customer_since_agent == 0 and last_agent is not None
            customer_since_agent += 1
            complaint = bool(COMPLAINT_RE.search(text))
            tp = _first(R["tp_customer"], low)
            if tp:
                tags.append(_tag(i, TagLabel.THIRD_PARTY, CONF["third_party"], (tp.start(), tp.end()),
                                 "someone other than the borrower is on the line"))
            fc = _first(R["failed_customer"], low)
            if fc and first_reply and (last_agent_ask or last_agent_readout):
                tags.append(_tag(i, TagLabel.VERIFY_FAILED, CONF["failed"], (fc.start(), fc.end()),
                                 "customer refuses / cannot answer the verification question"))
            if first_reply and last_agent_namecheck and not tp:
                nc = _first(R["name_confirmed"], low)
                iu = _first(R["identity_unconfirmed"], low)
                if iu:
                    tags.append(_tag(i, TagLabel.IDENTITY_UNCONFIRMED, CONF["identity_unconfirmed"],
                                     (iu.start(), iu.end()), "evasive reply to the name check"))
                elif nc:
                    tags.append(_tag(i, TagLabel.NAME_CONFIRMED, CONF["name_confirmed"], (nc.start(), nc.end()),
                                     "customer confirms being the named borrower"))
            if complaint or tp or fc:
                continue  # E35: identity words inside a complaint never verify
            given = None
            if first_reply and last_agent_readout and AFFIRM_RE.search(text):
                m = AFFIRM_RE.search(text)
                tags.append(_tag(i, TagLabel.VERIFY_GIVEN, CONF["given"], (m.start(), m.end()),
                                 "customer confirms a read-out (not verification)", factor=last_agent_readout,
                                 readout=True))
                continue
            if first_reply and last_agent_ask:
                given = _given_factor(text, last_agent_ask)
                if given:
                    tags.append(_tag(i, TagLabel.VERIFY_GIVEN, CONF["given"], given[1],
                                     f"customer answers the {last_agent_ask} question", factor=given[0]))
                    continue
            # volunteered identifiers
            cid = CID_RE.search(text)
            if cid:
                tags.append(_tag(i, TagLabel.VERIFY_GIVEN, CONF["given_volunteered"], (cid.start(), cid.end()),
                                 "customer volunteers customer ID", factor="customer_id"))
            elif VOLUNTEER_DOB_RE.search(text) and DATE_RE.search(text):
                m = DATE_RE.search(text)
                tags.append(_tag(i, TagLabel.VERIFY_GIVEN, CONF["given_volunteered"], (m.start(), m.end()),
                                 "customer volunteers date of birth", factor="dob"))
    return tags


# --------------------------------------------------------------------------- public API

def tag(call: Call) -> list[Tag]:
    """Tag every utterance of ``call`` with regex rules (profanity + compliance)."""
    return _profanity_tags(call) + _compliance_tags(call)


def tag_profanity(call: Call) -> list[Tag]:
    """Only PROFANE / ABUSE_THREAT / REPORTED_ABUSE tags."""
    return _profanity_tags(call)


def tag_compliance(call: Call) -> list[Tag]:
    """Only verification / disclosure tags."""
    return _compliance_tags(call)
