"""Normalization, merged views and PII masking."""
from __future__ import annotations

import pytest

from src.preprocess.mask import mask_pii
from src.preprocess.merge import merged_views
from src.preprocess.normalize import normalize
from tests.conftest import make_call


@pytest.mark.parametrize("raw,needle", [("f u c k off", "fuck"), ("s.h.i.t", "shit"), ("b1tch", "bitch"),
                                        ("a$$hole", "asshole"), ("Fuuuuuck", "fuuck"), ("sh!t", "sh!t"),
                                        ("H3ll", "hell")])
def test_normalize(raw, needle):
    assert needle in normalize(raw).text


def test_normalize_keeps_amounts_and_ids():
    t = normalize("Pay 5000 rupees, CID77821, 4412").text
    assert "5000" in t and "cid77821" in t and "4412" in t


def test_masked_flag():
    assert normalize("ch***ya").masked and normalize("you (beep)").masked
    assert not normalize("hello").masked


def test_offsets_map_back_to_original():
    raw = "Hey f u c k off"
    n = normalize(raw)
    i = n.text.index("fuck")
    s, e = n.orig_span(i, i + 4)
    assert raw[s:e] == "f u c k"


def test_merged_views_join_same_speaker_runs():
    call = make_call(("Agent", "hi"), ("Customer", "You absolute moth"), ("Customer", "erfucker"), ("Agent", "ok"))
    views = merged_views(call, sep="")
    assert len(views) == 1 and views[0].idxs == [1, 2]
    assert "motherfucker" in views[0].text
    assert views[0].locate(views[0].text.index("fucker")) == 2


@pytest.mark.parametrize("raw,tag", [("Your EMI of 5000 rupees", "[AMOUNT]"), ("Rs.5000/-", "[AMOUNT]"),
                                     ("1.2 lakh", "[AMOUNT]"), ("paanch hazaar", "[AMOUNT]"),
                                     ("5th July 1985", "[DATE]"), ("15/03", "[DATE]"), ("CID77821", "[CUSTOMER_ID]"),
                                     ("ending with 4412", "[ACCT_LAST4]"), ("9876543210", "[PHONE]"),
                                     ("Mr. Rahul", "[NAME]"), ("ABCDE1234F", "[PAN]")])
def test_mask_pii(raw, tag):
    out = mask_pii(raw)
    assert tag in out
    import re
    assert not any(ch.isdigit() for ch in re.sub(r"\[[A-Z_0-9]+\]", "", out)), out
