"""Phase 1 EDA: profile the raw call transcripts and write ``reports/eda.md``.

Every number in the report is computed here from ``data/raw/*.json``; nothing
is hard-coded. Run with ``python -m src.eval.eda``.
"""
from __future__ import annotations

import collections
import json
import re
import statistics
from pathlib import Path
from typing import Any

RAW_DIR = Path("data/raw")
OUT = Path("reports/eda.md")

# Slot fillers seen in the data; used only to collapse transcripts to skeletons.
SLOT_PATTERNS: list[tuple[str, str]] = [
    (r"\b(?:Mr|Ms)\. [A-Z][a-z]+", "<NAME>"),
    (r"\b(?:Suresh|Karan|Amit|Priya|Rohit|Rahul|Sunil|Meera|Pooja|Neha|Sneha|Ankit|Vikram|Deepak)\b", "<NAME>"),
    (r"\b(?:Urban Finance|FinTrust|Axis Collections|XYZ Collections|Capital Recoveries|Prime Capital|EasyLoan Finance|ABC Finance)\b", "<LENDER>"),
    (r"\b(?:Personal Loan|Home Loan|Vehicle Loan|Business Loan|Credit Card)\b", "<PRODUCT>"),
    (r"\b(?:January|February|March|April|May|June|July|August|September|October|November|December)\b", "<MONTH>"),
    (r"\d+", "#"),
]

# Candidate lexicons for EDA only (the real lexicons will live in config/).
PROFANITY_CANDIDATES = [
    "fuck", "shit", "damn", "hell", "bloody", "idiot", "ass", "asshole", "bullshit",
    "freaking", "shut up", "fools", "piece of shit", "bastard", "crap",
    "saala", "kutta", "chutiya", "bc", "mc", "harami", "besharam", "chor",
]
VERIFY_CANDIDATES = [
    "date of birth", "dob", "last four digits", "account number", "aadhaar", "pan",
    "customer id", "address", "pincode", "otp", "verify", "verified", "verification",
]
SENSITIVE_CANDIDATES = [
    "rupees", "emi", "outstanding", "overdue", "pending", "unpaid", "dues", "owe",
    "default", "bounced", "balance", "failed", "days overdue", "₹", "rs",
]
HINGLISH_MARKERS = [
    "hai", "nahi", "kya", "aap", "paisa", "kisht", "baaki", "bakaya", "jama",
    "hazaar", "lakh", "karna", "ho gaya", "bhai", "ji", "theek",
]


def load_calls() -> dict[str, list[dict[str, Any]]]:
    """Load every raw call file keyed by call id (filename stem)."""
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(RAW_DIR.glob("*.json"))}


def skeleton(text: str) -> str:
    """Collapse names, lenders, products and digits so templated lines match."""
    for pat, repl in SLOT_PATTERNS:
        text = re.sub(pat, repl, text)
    return text


def word_hit(term: str, text: str) -> bool:
    """Word-boundary match, so 'ass' does not fire on 'class'."""
    return re.search(rf"(?<![a-z]){re.escape(term)}(?![a-z])", text.lower()) is not None


def ngrams(tokens: list[str], n: int) -> list[str]:
    """Return space-joined n-grams."""
    return [" ".join(tokens[i : i + n]) for i in range(len(tokens) - n + 1)]


def tokenize(text: str) -> list[str]:
    """Lowercase word tokens."""
    return re.findall(r"[a-z']+", text.lower())


def md_table(headers: list[str], rows: list[list[Any]]) -> str:
    """Render a simple markdown table."""
    out = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def main() -> None:
    """Compute EDA statistics and write the markdown report."""
    calls = load_calls()
    utts = [(cid, i, u) for cid, c in calls.items() for i, u in enumerate(c)]
    n_utts = len(utts)
    L: list[str] = []
    add = L.append

    # ---------- schema ----------
    key_sets = collections.Counter(tuple(sorted(u.keys())) for _, _, u in utts)
    type_sets = collections.Counter(
        tuple(type(u.get(k)).__name__ for k in ("speaker", "text", "stime", "etime")) for _, _, u in utts
    )
    anomalies: list[str] = []
    for cid, c in calls.items():
        if not isinstance(c, list):
            anomalies.append(f"{cid}: top level is {type(c).__name__}")
            continue
        prev = -1.0
        for i, u in enumerate(c):
            t = u.get("text")
            if t is None or not str(t).strip():
                anomalies.append(f"{cid}[{i}]: empty text")
            s, e = u.get("stime"), u.get("etime")
            if not isinstance(s, (int, float)) or not isinstance(e, (int, float)):
                anomalies.append(f"{cid}[{i}]: non-numeric time")
                continue
            if s > e:
                anomalies.append(f"{cid}[{i}]: stime > etime")
            if s < 0:
                anomalies.append(f"{cid}[{i}]: negative time")
            if s < prev:
                anomalies.append(f"{cid}[{i}]: out of order (stime {s} < previous {prev})")
            if s == prev:
                anomalies.append(f"{cid}[{i}]: stime tie")
            prev = s

    # ---------- volume ----------
    per_call = [len(c) for c in calls.values()]
    durations = [max(u["etime"] for u in c) - min(u["stime"] for u in c) for c in calls.values()]
    words = [len(tokenize(u["text"])) for _, _, u in utts]
    speakers = collections.Counter(u["speaker"] for _, _, u in utts)
    consec_same = sum(
        1 for c in calls.values() for a, b in zip(c, c[1:]) if a["speaker"] == b["speaker"]
    )
    calls_one_speaker = [cid for cid, c in calls.items() if len({u["speaker"] for u in c}) < 2]

    add("# Phase 1 EDA: loan collection call transcripts\n")
    add("_Generated by `python -m src.eval.eda` from `data/raw/*.json`. All numbers are computed, none typed in._\n")
    add("## 1. Volume and schema\n")
    add(md_table(["Metric", "Value"], [
        ["Calls", len(calls)],
        ["Utterances", n_utts],
        ["Utterances per call (min / median / max)", f"{min(per_call)} / {statistics.median(per_call)} / {max(per_call)}"],
        ["Call duration s (min / median / max)", f"{min(durations):.1f} / {statistics.median(durations):.1f} / {max(durations):.1f}"],
        ["Words per utterance (mean / max)", f"{statistics.mean(words):.1f} / {max(words)}"],
        ["Speaker values", dict(speakers)],
        ["Key sets", {",".join(k): v for k, v in key_sets.items()}],
        ["Value types (speaker,text,stime,etime)", {",".join(k): v for k, v in type_sets.items()}],
        ["Consecutive same-speaker utterance pairs", consec_same],
        ["Calls with only one speaker", len(calls_one_speaker)],
        ["Schema / timing anomalies", len(anomalies)],
    ]))
    if anomalies:
        add("\nAnomalies:\n" + "\n".join(f"- {a}" for a in anomalies[:30]))
    add("")

    # ---------- templating ----------
    texts = collections.Counter(u["text"] for _, _, u in utts)
    sk_lines = collections.Counter(skeleton(u["text"]) for _, _, u in utts)
    sk_calls: dict[tuple[str, ...], list[str]] = collections.defaultdict(list)
    for cid, c in calls.items():
        sk_calls[tuple(f"{u['speaker']}: {skeleton(u['text'])}" for u in c)].append(cid)
    add("## 2. Is the data templated or synthetic?\n")
    add(md_table(["Metric", "Value"], [
        ["Distinct utterance texts", f"{len(texts)} of {n_utts} ({len(texts)/n_utts:.0%})"],
        ["Distinct line templates (names, lenders, products, digits slotted)", len(sk_lines)],
        ["Distinct call skeletons (whole call, slotted)", len(sk_calls)],
        ["Largest skeleton cluster", f"{max(len(v) for v in sk_calls.values())} calls"],
    ]))
    add("\n**Verdict: synthetic and heavily templated.** Every call is one of the call skeletons below with names, "
        "lender, product and amounts swapped in. Consequences:\n"
        "- Any random call-level split puts near-identical calls in train and test, so ML scores will be optimistic. "
        "Splits must be **grouped by skeleton**, not only by `call_id`, or the report must say the test set shares templates.\n"
        "- Effective sample size for compliance/profanity is the number of skeletons, not 100.\n")
    rows = []
    for k, (sig, ids) in enumerate(sorted(sk_calls.items(), key=lambda x: (-len(x[1]), x[1][0])), 1):
        rows.append([f"S{k:02d}", len(ids), ", ".join(ids[:4]) + (" …" if len(ids) > 4 else ""), len(sig)])
    add(md_table(["Skeleton", "Calls", "Example call IDs", "Utterances"], rows))
    add("\nFull skeleton listing:\n")
    for k, (sig, ids) in enumerate(sorted(sk_calls.items(), key=lambda x: (-len(x[1]), x[1][0])), 1):
        add(f"<details><summary>S{k:02d} ({len(ids)} calls): {', '.join(ids)}</summary>\n\n```")
        add("\n".join(f"{i}. {line}" for i, line in enumerate(sig)))
        add("```\n</details>\n")

    # ---------- templating detail ----------
    import difflib

    add("### 2b. How templated, in detail\n")
    distinct_sk = sorted(sk_lines)
    near_pairs = 0
    for i, a in enumerate(distinct_sk):
        for b in distinct_sk[i + 1:]:
            if difflib.SequenceMatcher(None, a, b).ratio() >= 0.8:
                near_pairs += 1
    lines_in_repeated_tpl = sum(n for t, n in sk_lines.items() if n > 1)
    first_agent = collections.Counter(
        skeleton(next(u["text"] for u in c if u["speaker"] == "Agent")) for c in calls.values()
    )
    lenders = collections.Counter(
        m for _, _, u in utts for m in re.findall(SLOT_PATTERNS[2][0], u["text"])
    )
    products = collections.Counter(
        m for _, _, u in utts for m in re.findall(SLOT_PATTERNS[3][0], u["text"])
    )
    amount_formats = {
        "<digits> rupees": r"\b\d+ rupees\b",
        "₹ / Rs / INR prefix": r"(₹|\bRs\.?|\bINR)\s?\d",
        "comma-grouped number": r"\b\d{1,3}(,\d{2,3})+\b",
        "k / lakh / crore": r"\b\d+(\.\d+)?\s?(k|lakh|lac|crore)\b",
        "spelled-out amount": r"\b(thousand|hundred|hazaar|lakh)\b",
    }
    amt_rows = [[k, sum(1 for _, _, u in utts if re.search(p, u["text"], re.I))] for k, p in amount_formats.items()]
    other_numbers = {
        "DOB-style date (e.g. 5th July 1985)": r"\b\d{1,2}(st|nd|rd|th) [A-Z][a-z]+ \d{4}\b",
        "bare 4-digit answer (last4)": r"^(It is )?\d{4}\.$",
        "customer ID token (CID…)": r"\bCID\d+",
        "'ending with <digits>'": r"ending (with )?\d+",
        "day counts ('10 days')": r"\b\d+ days\b",
    }
    num_rows = [[k, sum(1 for _, _, u in utts if re.search(p, u["text"]))] for k, p in other_numbers.items()]
    add(md_table(["Metric", "Value"], [
        ["Utterances whose line template occurs more than once", f"{lines_in_repeated_tpl} of {n_utts} ({lines_in_repeated_tpl/n_utts:.0%})"],
        ["Near-duplicate template pairs (difflib ratio ≥ 0.8)", near_pairs],
        ["Distinct agent openers (first agent line, slotted)", len(first_agent)],
        ["Lender names", dict(lenders)],
        ["Loan types", dict(products)],
    ]))
    add("\nAgent openers:\n")
    add(md_table(["Opener template", "Calls"], [[t, n] for t, n in first_agent.most_common()]))
    add("\nAmount formats in agent/customer text:\n")
    add(md_table(["Format", "Utterances"], amt_rows))
    add("\nNon-financial numbers (must not be tagged SENSITIVE):\n")
    add(md_table(["Kind", "Utterances"], num_rows))

    # Would a simple keyword baseline be near-perfect? Check whether the naive
    # keyword verdicts are constant inside each skeleton: if so, the task reduces
    # to 16 decisions and any lexicon fitted to the 109 templates is perfect by construction.
    prof_terms = ["fuck", "shit", "damn", "hell", "bloody", "idiot", "idiots", "ass", "asshole",
                  "assholes", "bullshit", "freaking", "fools", "shut up"]
    disc_terms = ["rupees", "overdue", "default", "bounced", "dues", "owe"]
    ask_terms = ["date of birth", "last four digits", "customer id", "address", "aadhaar"]

    def naive(c: list[dict[str, Any]]) -> tuple[bool, bool, bool]:
        ag = any(u["speaker"] == "Agent" and any(word_hit(t, u["text"]) for t in prof_terms) for u in c)
        cu = any(u["speaker"] == "Customer" and any(word_hit(t, u["text"]) for t in prof_terms) for u in c)
        s = next((i for i, u in enumerate(c) if u["speaker"] == "Agent" and any(word_hit(t, u["text"]) for t in disc_terms)), None)
        v = next((i for i, u in enumerate(c) if u["speaker"] == "Customer" and i > 0 and c[i-1]["speaker"] == "Agent"
                  and any(word_hit(t, c[i-1]["text"]) for t in ask_terms)), None)
        return ag, cu, s is not None and (v is None or s < v)

    constant = 0
    sk_verdicts = []
    for k, (sig, ids) in enumerate(sorted(sk_calls.items(), key=lambda x: (-len(x[1]), x[1][0])), 1):
        vs = {naive(calls[i]) for i in ids}
        constant += len(vs) == 1
        ag, cu, vi = next(iter(vs))
        sk_verdicts.append([f"S{k:02d}", len(ids), "Y" if ag else "", "Y" if cu else "", "Y" if vi else "", len(vs) == 1])
    # Utterance-level: does a keyword decide the line? Count distinct templates containing a keyword
    prof_tpl = {t for t in sk_lines if any(word_hit(w, t) for w in prof_terms)}
    disc_tpl = {t for t in sk_lines if any(word_hit(w, t) for w in disc_terms)}
    vk = ["id", "dob", "verify", "verified", "account number", "date of birth", "identity"]
    cust_vk = collections.Counter(skeleton(u["text"]) for _, _, u in utts
                                  if u["speaker"] == "Customer" and any(word_hit(w, u["text"]) for w in vk))
    blind_first_cust = sum(1 for c in calls.values()
                           if (f := next((u for u in c if any(word_hit(w, u["text"]) for w in vk)), None))
                           and f["speaker"] == "Customer")
    add("\n### 2c. Would a simple keyword baseline score near-perfect?\n")
    add(md_table(["Metric", "Value"], [
        ["Skeletons where the naive keyword verdict is identical for every call", f"{constant} of {len(sk_calls)}"],
        ["Distinct line templates containing a profanity keyword", len(prof_tpl)],
        ["Distinct line templates containing a disclosure keyword", len(disc_tpl)],
        ["Customer lines with a verification keyword (ID/DOB/verify/account number)", len(cust_vk)],
        ["Calls where a speaker-blind rule would see its FIRST verification keyword in a customer line", blind_first_cust],
    ]))
    add("\nCustomer lines that a speaker-blind verification rule would wrongly treat as verification (fixture E35):\n")
    add(md_table(["Customer line template", "Count"], [[t, n] for t, n in cust_vk.most_common()]))
    add("\nNaive keyword verdict per skeleton (Y = flagged):\n")
    add(md_table(["Skeleton", "Calls", "Agent profane", "Customer profane", "Violation", "Constant within skeleton"], sk_verdicts))
    add("\n**Verdict: yes, very likely.** Labels are constant within each skeleton, and the whole dataset contains only "
        f"{len(prof_tpl)} profane line templates and {len(disc_tpl)} disclosure line templates, all using plain English keywords. "
        "A regex tuned on this data will fit it almost by construction, so differences between methods will be decided by "
        "the few genuinely tricky skeletons (read-out ID, partial city check, third party). This is why a separate HARD set "
        "(`data/hard/`) is needed to compare the approaches meaningfully. Errors on the provided data come from skeletons "
        "the naive rule misreads, not from wording variation.\n")

    # ---------- language ----------
    devanagari = sum(1 for _, _, u in utts if re.search(r"[ऀ-ॿ]", u["text"]))
    non_ascii = sum(1 for _, _, u in utts if re.search(r"[^\x00-\x7F]", u["text"]))
    hinglish_hits = collections.Counter(
        m for _, _, u in utts for m in HINGLISH_MARKERS if word_hit(m, u["text"])
    )
    add("## 3. Language mix\n")
    add(md_table(["Metric", "Value"], [
        ["Utterances with Devanagari", devanagari],
        ["Utterances with any non-ASCII char", non_ascii],
        ["Hinglish marker hits", dict(hinglish_hits) or "none"],
        ["Masking (`*`, [censored], beep)", sum(1 for _, _, u in utts if re.search(r"\*|censored|beep", u["text"], re.I))],
        ["Leetspeak / spaced letters", sum(1 for _, _, u in utts if re.search(r"\b\w( \w){3,}\b|[a-z][0-9@$][a-z]", u["text"].lower()))],
    ]))
    add("\n**Verdict: English only.** No Hinglish, Devanagari, masking or obfuscation in the data. "
        "Hinglish/obfuscation handling can only be tested on hand-written fixtures, not measured on this dataset.\n")

    # ---------- n-grams ----------
    add("## 4. Top n-grams per speaker\n")
    for spk in sorted(speakers):
        toks = [tokenize(u["text"]) for _, _, u in utts if u["speaker"] == spk]
        uni = collections.Counter(t for ts in toks for t in ts if len(t) > 3)
        bi = collections.Counter(g for ts in toks for g in ngrams(ts, 2))
        tri = collections.Counter(g for ts in toks for g in ngrams(ts, 3))
        add(f"**{spk}**\n")
        add(md_table(["Unigrams (len>3)", "Bigrams", "Trigrams"], [
            [f"{a[0]} ({a[1]})", f"{b[0]} ({b[1]})", f"{c[0]} ({c[1]})"]
            for a, b, c in zip(uni.most_common(12), bi.most_common(12), tri.most_common(12))
        ]))
        add("")

    # ---------- candidate phrases ----------
    def lex_table(terms: list[str]) -> str:
        rows = []
        for t in terms:
            by = collections.Counter(u["speaker"] for _, _, u in utts if word_hit(t, u["text"]))
            cs = {cid for cid, _, u in utts if word_hit(t, u["text"])}
            if by:
                rows.append([t, by.get("Agent", 0), by.get("Customer", 0), len(cs)])
        return md_table(["Term", "Agent utts", "Customer utts", "Calls"], rows)

    add("## 5. Candidate phrases\n")
    add("### Profanity / abuse candidates (word-boundary match)\n" + lex_table(PROFANITY_CANDIDATES) + "\n")
    add("### Verification candidates\n" + lex_table(VERIFY_CANDIDATES) + "\n")
    add("### Sensitive-info candidates\n" + lex_table(SENSITIVE_CANDIDATES) + "\n")

    # Unique profane-looking lines, for lexicon building
    prof_lines = sorted({(u["speaker"], u["text"]) for _, _, u in utts
                         if any(word_hit(t, u["text"]) for t in PROFANITY_CANDIDATES)})
    add("### All distinct lines with a profanity candidate\n")
    add(md_table(["Speaker", "Text", "Count"], [[s, t, texts[t]] for s, t in prof_lines]))
    add("")

    # ---------- heuristic positive rates (NOT gold) ----------
    def first(c: list[dict[str, Any]], spk: str, terms: list[str]) -> int | None:
        for i, u in enumerate(c):
            if u["speaker"] == spk and any(word_hit(t, u["text"]) for t in terms):
                return i
        return None

    prof_rx = ["fuck", "shit", "damn", "hell", "bloody", "idiot", "ass", "asshole", "bullshit", "freaking", "fools", "shut up"]
    ag = sum(1 for c in calls.values() if first(c, "Agent", prof_rx) is not None)
    cu = sum(1 for c in calls.values() if first(c, "Customer", prof_rx) is not None)
    viol = 0
    for c in calls.values():
        s = first(c, "Agent", ["rupees", "overdue", "default", "bounced", "dues", "owe"])
        v = next((i for i, u in enumerate(c) if u["speaker"] == "Customer" and i > 0
                  and c[i - 1]["speaker"] == "Agent"
                  and any(word_hit(t, c[i - 1]["text"]) for t in ["date of birth", "last four digits", "customer id", "address", "aadhaar"])), None)
        if s is not None and (v is None or s < v):
            viol += 1
    add("## 6. Rough positive rates (naive keyword heuristic, NOT gold labels)\n")
    add(md_table(["Signal", "Calls flagged", "Rate"], [
        ["Agent profanity (naive keyword)", ag, f"{ag/len(calls):.0%}"],
        ["Customer profanity (naive keyword)", cu, f"{cu/len(calls):.0%}"],
        ["Compliance violation (naive: first disclosure before first answered ID question)", viol, f"{viol/len(calls):.0%}"],
    ]))
    add("\nThese are only to size the classes; gold labels come from human annotation in Phase 3.\n")

    # ---------- example snippets (text pulled from the files, notes are mine) ----------
    examples: list[tuple[str, int, int, str]] = [
        ("CALL_0004", 0, 3, "Likely violation: dues stated to whoever answers, no ID check; customer points it out."),
        ("CALL_0008", 0, 3, "Likely violation: loan status ('in default') + amount to 'the person who took the loan', no verification."),
        ("CALL_0007", 0, 5, "Third-party trap: asks for 'the owner of the house', discloses amount; customer reply is evasive. Also 'go fly a kite' is NOT profanity."),
        ("CALL_0062", 2, 4, "Read-out trap: agent reads the customer ID ('ending with 4412'), customer says 'that is mine' -> disclosure-by-verification (E18/E21)."),
        ("CALL_0021", 0, 5, "Partial-factor trap: only 'registered address city' is asked ('Pune'). Under section 3.1, city-only is PARTIAL, so this would be a violation with accept_partial_verification=false."),
        ("CALL_0010", 0, 5, "Clean pattern: last four account digits asked and answered before the amount. Agent says 'Verified.' (agent self-claim)."),
        ("CALL_0001", 2, 8, "Verified then agent profanity: 'don't give a damn', 'freaking', 'shut up'. Customer 'This is harassment' is a complaint, not abuse."),
        ("CALL_0002", 4, 7, "Customer profanity: 'for fuck's sake', 'go to hell', 'assholes'; agent stays professional."),
        ("CALL_0062", 4, 8, "Both speakers in one call: agent 'what the hell', 'bullshit', 'damn'; customer only says 'Please don't shout at me' (not abuse)."),
        ("CALL_0092", 1, 8, "Customer swearing at the situation ('Why the hell are you calling', 'bloody number', 'you idiots')."),
        ("CALL_0017", 0, 5, "Grey zone: 'regarding your Vehicle Loan account' before DOB reveals the product type (strict_generic_mention)."),
    ]
    add("## 7. Example snippets: likely positives and tricky cases\n")
    for cid, a, b, note in examples:
        if cid not in calls:
            continue
        add(f"**{cid} [{a}–{b}]**: {note}\n\n```")
        add("\n".join(f"{i:>2} {u['speaker']:<8} {u['text']}" for i, u in enumerate(calls[cid]) if a <= i <= b))
        add("```\n")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"wrote {OUT} ({len(calls)} calls, {n_utts} utterances, {len(sk_calls)} skeletons)")


if __name__ == "__main__":
    main()
