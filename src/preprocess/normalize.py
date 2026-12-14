"""Layer 1 text normalization with an offset map back to the original text.

``normalize`` returns the normalized string plus, for every normalized character,
the index of the original character it came from, so spans found on normalized
text can be reported on the original utterance.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

LEET = {"@": "a", "0": "o", "1": "i", "$": "s", "3": "e"}
MASK_RE = re.compile(r"\w\*+\w*|\*{2,}|\[(?:censored|bleep|beep|redacted|profanity)\]|\((?:beep|bleep)\)|<(?:profanity|beep|bleep)>", re.I)
SPACED_RE = re.compile(r"\b(?:[a-z][ .\-_]){2,}[a-z]\b")


@dataclass
class Normalized:
    """Normalized text with provenance."""

    text: str
    offsets: list[int]  # offsets[i] = original index of text[i]
    masked: bool = False
    flags: list[str] = field(default_factory=list)

    def orig_span(self, start: int, end: int) -> tuple[int, int]:
        """Map a span on normalized text back to the original text (end exclusive)."""
        if not self.offsets:
            return (0, 0)
        end = max(end, start + 1)
        return (self.offsets[start], self.offsets[min(end, len(self.offsets)) - 1] + 1)


def _leet_token(tok: str) -> str:
    """Map leetspeak only in tokens that are mostly letters (keeps '5000', 'CID77821')."""
    letters = sum(c.isalpha() for c in tok)
    others = sum(c in LEET for c in tok)
    foreign_digits = any(c.isdigit() and c not in LEET for c in tok)
    if letters == 0 or others == 0 or others > letters or foreign_digits:
        return tok
    return "".join(LEET.get(c, c) for c in tok)


def normalize(text: str, leet: bool = True) -> Normalized:
    """Lowercase, map leetspeak, rejoin spaced letters, collapse 3+ repeats to 2.

    Args:
        text: original utterance text.
        leet: apply leetspeak mapping (on for profanity, off for compliance).
    """
    flags: list[str] = []
    masked = bool(MASK_RE.search(text))
    if masked:
        flags.append("masked")
    chars = list(text.lower())
    offs = list(range(len(text)))

    # 1. leetspeak, token by token (same length, offsets unchanged)
    if leet:
        s = "".join(chars)
        mapped = re.sub(r"[A-Za-z0-9@$]+", lambda m: _leet_token(m.group()), s)
        if mapped != s:
            flags.append("leet")
        chars = list(mapped)

    # 2. rejoin spaced / dotted single letters: "f u c k", "f.u.c.k"
    s = "".join(chars)
    new_chars: list[str] = []
    new_offs: list[int] = []
    pos = 0
    for m in SPACED_RE.finditer(s):
        new_chars += chars[pos:m.start()]
        new_offs += offs[pos:m.start()]
        for k in range(m.start(), m.end()):
            if chars[k].isalpha():
                new_chars.append(chars[k])
                new_offs.append(offs[k])
        pos = m.end()
        flags.append("spaced")
    new_chars += chars[pos:]
    new_offs += offs[pos:]
    chars, offs = new_chars, new_offs

    # 3. collapse runs of 3+ identical letters to 2 ("fuuuuck" -> "fuuck"; lexicons use letter+ patterns)
    out_c: list[str] = []
    out_o: list[int] = []
    for c, o in zip(chars, offs):
        if len(out_c) >= 2 and c.isalpha() and out_c[-1] == c and out_c[-2] == c:
            if "repeats" not in flags:
                flags.append("repeats")
            continue
        out_c.append(c)
        out_o.append(o)
    return Normalized(text="".join(out_c), offsets=out_o, masked=masked, flags=sorted(set(flags)))
