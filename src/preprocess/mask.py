"""PII masking before any LLM call (rigor rule 10). Types are kept: [AMOUNT], [DATE], [ACCT_LAST4], ..."""
from __future__ import annotations

import re

MONTHS = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
NUMWORDS = r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|lakh|lac|crore|ek|do|teen|char|paanch|das|bees|pachaas|hazaar|hazar|dedh|dhai|sau)"

# Order matters: most specific first.
PATTERNS: list[tuple[str, str]] = [
    (r"[\w.+-]+@[\w-]+\.[\w.]+", "[EMAIL]"),
    (r"(?:\+91[\s-]?)?\b[6-9]\d{9}\b", "[PHONE]"),
    (r"\b[A-Z]{5}\d{4}[A-Z]\b", "[PAN]"),
    (r"\b\d{4}\s?\d{4}\s?\d{4}\b", "[AADHAAR]"),
    (r"\b(?:CID|CUST|LN|LAN|ACC)[-_ ]?\d+\b", "[CUSTOMER_ID]"),
    (r"(?i)\b(?:ending|ends|last (?:four|4) digits?)\s+(?:with|in|is)?\s*\d{2,6}\b", "[ACCT_LAST4]"),
    (rf"(?i)\b\d{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?{MONTHS}\.?,?\s*(?:\d{{2,4}})?\b", "[DATE]"),
    (rf"(?i)\b{MONTHS}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s*(?:\d{{4}})?\b", "[DATE]"),
    (r"\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b", "[DATE]"),
    (r"(?i)(?:₹|\brs\.?|\binr)\s?\d[\d,]*(?:\.\d+)?(?:\s?/-)?", "[AMOUNT]"),
    (r"(?i)\b\d[\d,]*(?:\.\d+)?\s?(?:k|lakh|lakhs|lac|crore|cr)\b", "[AMOUNT]"),
    (r"(?i)\b\d[\d,]*(?:\.\d+)?\s?(?:rupees|rs|inr|/-)", "[AMOUNT]"),
    (rf"(?i)\b(?:{NUMWORDS}[\s-]+)+(?:rupees|rupaye|rupay|hazaar|hazar|thousand|lakh|lac)\b", "[AMOUNT]"),
    (r"\b(?:Mr|Ms|Mrs|Dr)\.?\s+[A-Z][a-z]+", "[NAME]"),
    (r"\b\d{4,}\b", "[NUMBER]"),
]
_COMPILED = [(re.compile(p), r) for p, r in PATTERNS]


def mask_pii(text: str, names: list[str] | None = None) -> str:
    """Replace digits, amounts, dates, names and IDs with typed placeholders.

    Args:
        text: utterance text.
        names: extra person names to mask (e.g. names found in the agent's greeting).
    """
    out = text
    for rx, repl in _COMPILED:
        out = rx.sub(repl, out)
    for n in names or []:
        out = re.sub(rf"\b{re.escape(n)}\b", "[NAME]", out)
    return out
