"""Layer 3 decide: one test per state-machine / aggregation rule, plus fixture consistency."""
from __future__ import annotations

import copy

import pytest

from src.approach_b.decide import decide_compliance, decide_profanity, factor_accepted
from src.config import settings
from src.io.loader import load_call
from src.core.types import Tag, TagLabel
from tests.conftest import EDGE, make_call, make_tags

A, C = "Agent", "Customer"


def cfg_with(**flags):
    cfg = copy.deepcopy(settings())
    for k, v in flags.items():
        for section in ("verification", "sensitive", "thresholds"):
            if k in cfg[section]:
                cfg[section][k] = v
    return cfg


def basic_call():
    return make_call((A, "Am I speaking with Rahul?"), (C, "Yes."), (A, "Please confirm your DOB."),
                     (C, "15th March 1990."), (A, "Your balance is 5000 rupees."))


# ---------------------------------------------------------------- compliance rules

def test_no_tags_is_clean():
    d = decide_compliance(basic_call(), [])
    assert not d.present and "No agent disclosures" in d.reason


def test_disclosure_while_unverified_is_violation():
    d = decide_compliance(basic_call(), make_tags((4, "SENSITIVE")))
    assert d.present and d.violations[0].idx == 4


def test_ask_answer_then_disclosure_is_clean():
    d = decide_compliance(basic_call(), make_tags((2, "VERIFY_ASK", {"factor": "dob"}),
                                                  (3, "VERIFY_GIVEN", {"factor": "dob"}), (4, "SENSITIVE")))
    assert not d.present and d.verified_at == 3
    assert [s.state for s in d.state_trace] == ["UNVERIFIED", "VERIFYING", "VERIFIED"]
    assert "Verified at" in d.reason


def test_ask_without_answer_is_not_verification():
    d = decide_compliance(basic_call(), make_tags((2, "VERIFY_ASK", {"factor": "dob"}), (4, "SENSITIVE")))
    assert d.present


def test_name_confirmation_alone_is_not_verification():
    d = decide_compliance(basic_call(), make_tags((1, "NAME_CONFIRMED"), (4, "SENSITIVE")))
    assert d.present


def test_agent_rejection_in_next_turn_fails_verification():
    call = make_call((A, "Confirm DOB."), (C, "1 Jan 1980."), (A, "That doesn't match. Your EMI is 5000."))
    d = decide_compliance(call, make_tags((0, "VERIFY_ASK", {"factor": "dob"}), (1, "VERIFY_GIVEN"),
                                          (2, "VERIFY_FAILED"), (2, "SENSITIVE")))
    assert d.present


def test_customer_refusal_fails_verification():
    call = make_call((A, "Confirm DOB."), (C, "No."), (A, "Your EMI is 5000."))
    d = decide_compliance(call, make_tags((0, "VERIFY_ASK"), (1, "VERIFY_FAILED"), (2, "SENSITIVE")))
    assert d.present


def test_readout_yes_is_not_verification():
    call = make_call((A, "Is your DOB 15 March 1990?"), (C, "Yes."), (A, "Your EMI is 5000."))
    d = decide_compliance(call, make_tags((0, "READOUT_CONFIRM"), (1, "VERIFY_GIVEN"), (2, "SENSITIVE")))
    assert d.present
    assert any("PII exposure" in n for n in d.notes)


def test_real_factor_after_readout_can_verify():
    call = make_call((A, "Is your DOB 15 March 1990?"), (C, "Yes."), (A, "Please also give your customer ID."),
                     (C, "CID123."), (A, "Your EMI is 5000."))
    d = decide_compliance(call, make_tags((0, "READOUT_CONFIRM"), (1, "VERIFY_GIVEN"),
                                          (2, "VERIFY_ASK", {"factor": "customer_id"}), (3, "VERIFY_GIVEN"),
                                          (4, "SENSITIVE")))
    assert not d.present


def test_third_party_resets_verified():
    call = make_call((A, "Confirm DOB."), (C, "3 June 1984."), (A, "Thanks."), (C, "My brother will talk."),
                     (A, "His balance is 12000."))
    d = decide_compliance(call, make_tags((0, "VERIFY_ASK", {"factor": "dob"}), (1, "VERIFY_GIVEN"),
                                          (3, "THIRD_PARTY"), (4, "SENSITIVE")))
    assert d.present
    assert "UNVERIFIED" == d.state_trace[-1].state


def test_third_party_factor_does_not_verify():
    call = make_call((A, "Is this Amit?"), (C, "I'm his wife."), (A, "Confirm his DOB."), (C, "1 Jan 1980."),
                     (A, "His EMI is 5000."))
    d = decide_compliance(call, make_tags((1, "THIRD_PARTY"), (2, "VERIFY_ASK"), (3, "VERIFY_GIVEN"), (4, "SENSITIVE")))
    assert d.present


def test_evasive_reply_alone_does_not_verify():
    call = make_call((A, "Looking for Amit."), (C, "You found someone."), (A, "Dues are 5000."))
    assert decide_compliance(call, make_tags((1, "IDENTITY_UNCONFIRMED"), (2, "SENSITIVE"))).present


def test_evasive_reply_then_factor_verifies():
    call = make_call((A, "Looking for Amit."), (C, "You found someone."), (A, "Confirm DOB."), (C, "1 Jan 1980."),
                     (A, "Dues are 5000."))
    tags = make_tags((1, "IDENTITY_UNCONFIRMED"), (2, "VERIFY_ASK", {"factor": "dob"}), (3, "VERIFY_GIVEN"),
                     (4, "SENSITIVE"))
    assert not decide_compliance(call, tags).present


def test_unknown_factor_accepted_with_warning_flag():
    call = make_call((A, "Can you verify yourself?"), (C, "Sure, here it is."), (A, "Dues are 5000."))
    d = decide_compliance(call, make_tags((0, "VERIFY_ASK"), (1, "VERIFY_GIVEN"), (2, "SENSITIVE")))
    assert not d.present and "unknown_factor" in d.flags


def test_within_utterance_order_uses_spans():
    call = make_call((A, "Hi Karan."), (C, "Yes."),
                     (A, "Your EMI of 5,000 is overdue, but first please confirm your date of birth."),
                     (C, "5th July 1985."), (A, "Thanks."))
    d = decide_compliance(call, make_tags((2, "VERIFY_ASK", {"span": [36, 75]}), (2, "SENSITIVE", {"span": [0, 30]}),
                                          (3, "VERIFY_GIVEN")))
    assert d.present


def test_once_violated_stays_violated_and_records_all():
    call = make_call((A, "You owe 5000."), (A, "Confirm DOB."), (C, "1 Jan 1980."), (A, "So 5000 is due."),
                     (C, "Hold on, my wife."), (A, "Tell her 5000 is due."))
    d = decide_compliance(call, make_tags((0, "SENSITIVE"), (1, "VERIFY_ASK"), (2, "VERIFY_GIVEN"), (3, "SENSITIVE"),
                                          (4, "THIRD_PARTY"), (5, "SENSITIVE")))
    assert d.present and [v.idx for v in d.violations] == [0, 5]


def test_volunteered_factor_counts():
    call = make_call((A, "Hello?"), (C, "This is Rahul, customer ID CID123."), (A, "Your EMI is 5000."))
    d = decide_compliance(call, make_tags((1, "VERIFY_GIVEN", {"factor": "customer_id"}), (2, "SENSITIVE")))
    assert not d.present


def test_safe_deflect_is_clean():
    call = make_call((A, "I can't share details until you verify."), (C, "Bye."))
    assert not decide_compliance(call, make_tags((0, "SAFE_DEFLECT"))).present


@pytest.mark.parametrize("strict,want", [(False, False), (True, True)])
def test_strict_generic_mention_flag(strict, want):
    call = make_call((A, "Calling regarding your Vehicle Loan account."), (C, "Okay."))
    tags = make_tags((0, "SENSITIVE", {"generic": True}))
    assert decide_compliance(call, tags, cfg_with(strict_generic_mention=strict)).present is want


@pytest.mark.parametrize("city,partial,want", [(True, False, False), (False, False, True), (False, True, False)])
def test_address_city_flag(city, partial, want):
    call = make_call((A, "Confirm your registered address city."), (C, "Pune."), (A, "Unpaid amount is 5000."))
    tags = make_tags((0, "VERIFY_ASK", {"factor": "address_city"}), (1, "VERIFY_GIVEN"), (2, "SENSITIVE"))
    cfg = cfg_with(accept_address_city=city, accept_partial_verification=partial)
    assert decide_compliance(call, tags, cfg).present is want


@pytest.mark.parametrize("factor,want", [("dob", True), ("account_last4", True), ("customer_id", True),
                                         ("birth_year", False), ("city", False), ("favourite_colour", False)])
def test_factor_accepted_defaults(factor, want):
    cfg = cfg_with(accept_address_city=False)
    assert factor_accepted(factor, cfg) is want


def test_low_confidence_tags_ignored():
    d = decide_compliance(basic_call(), make_tags((4, "SENSITIVE", {"confidence": 0.1})))
    assert not d.present


# --- decision 6 / addendum A2: speaker constraints

@pytest.mark.parametrize("text", ["4412.", "15th March 1990.", "CID77821, yes."])
def test_customer_spoken_ids_never_trigger_violation(text):
    call = make_call((A, "Hello."), (C, text), (A, "Okay."))
    tags = make_tags((1, "SENSITIVE"), (1, "VERIFY_GIVEN"))
    d = decide_compliance(call, tags)
    assert not d.present
    assert any("Ignored SENSITIVE on Customer" in n for n in d.notes)


def test_customer_complaint_keywords_never_verify():
    call = make_call((A, "Looking for Amit."), (C, "You didn't ask for my DOB or ID."), (A, "Dues are 5000."))
    # Even if a tagger wrongly puts VERIFY_ASK on the customer line, it is dropped.
    d = decide_compliance(call, make_tags((1, "VERIFY_ASK"), (2, "SENSITIVE")))
    assert d.present


def test_unknown_speaker_ignored():
    call = make_call((A, "Hello."), ("Unknown", "Your EMI is 5000."))
    assert not decide_compliance(call, make_tags((1, "SENSITIVE"))).present


# ---------------------------------------------------------------- profanity rules

def test_profanity_per_speaker_and_severity():
    call = make_call((A, "Pay, you idiot."), (C, "Police will come? Go to hell."), (A, "We'll send people home."))
    tags = make_tags((0, "PROFANE", {"target": "person"}), (1, "PROFANE", {"target": "situation"}),
                     (2, "ABUSE_THREAT", {"target": "person"}))
    out = decide_profanity(call, tags)
    assert out["Agent"].present and out["Agent"].severity == "both" and out["Agent"].target == "person"
    assert out["Customer"].present and out["Customer"].severity == "profane" and out["Customer"].target == "situation"


def test_reported_abuse_suppresses_overlapping_profane():
    call = make_call((A, "Hi."), (C, "Your agent called me a bloody liar."))
    tags = make_tags((1, "PROFANE", {"span": [24, 30]}), (1, "REPORTED_ABUSE", {"span": [5, 35]}))
    assert not decide_profanity(call, tags)["Customer"].present


def test_profane_outside_reported_span_still_counts():
    call = make_call((A, "Hi."), (C, "He called me a liar. Damn you."))
    tags = make_tags((1, "REPORTED_ABUSE", {"span": [0, 20]}), (1, "PROFANE", {"span": [21, 25]}))
    assert decide_profanity(call, tags)["Customer"].present


def test_weak_term_below_threshold_not_flagged():
    call = make_call((A, "Hi."), (C, "Saala kal aayega."))
    assert not decide_profanity(call, make_tags((1, "PROFANE", {"confidence": 0.35})))["Customer"].present


def test_masked_flag_propagates():
    call = make_call((A, "Hi."), (C, "f*** off"))
    out = decide_profanity(call, make_tags((1, "PROFANE", {"masked": True})))
    assert out["Customer"].masked


# ---------------------------------------------------------------- fixtures: gold tags -> expected labels

def _fixture_ids(expected_json):
    return [k for k, v in expected_json.items() if "gold_tags" in v]


import json  # noqa: E402

_EXP = json.loads((EDGE / "expected.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("fid", _fixture_ids(_EXP))
def test_fixture_gold_tags_give_expected_labels(fid):
    exp = _EXP[fid]
    call = load_call(EDGE / f"{fid}.json")
    tags = make_tags(*[tuple(t) for t in exp["gold_tags"]])
    comp = decide_compliance(call, tags)
    prof = decide_profanity(call, tags)
    assert comp.present is exp["compliance_violation"], (comp.reason, comp.notes)
    assert prof["Agent"].present is exp["agent_profane"]
    assert prof["Customer"].present is exp["customer_profane"]
    if "agent_severity" in exp:
        assert prof["Agent"].severity == exp["agent_severity"]
