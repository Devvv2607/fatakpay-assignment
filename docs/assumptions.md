# Assumptions

Every assumption and dataset-specific decision used by the code, the labels and the report is listed here. Each item names its source and the effect if it is wrong. Config flags are in `config/settings.yaml` unless stated otherwise.

## Data

1. **The provided data is synthetic and templated: 100 calls, 16 templates, English only** (`reports/eda.md`).
   Effect if wrong: none on correctness; the template-grouped splits and template labeling would be more conservative than needed.
2. **Labels are constant within a template, so a representative's labels propagate to its template** (CLAUDE.md decision 12; `reports/template_check.md`).
   Effect if wrong: calls that differ from their representative get wrong gold labels, and every method is scored against them.
3. **The blind subset (15 calls, one per template, T08 excluded) is representative enough to detect pre-label bias** (decision 13).
   Effect if wrong: bias from the LLM pre-labels on T08, or on calls outside the subset, would go unmeasured.
4. **HARD-set labels drafted by an LLM and reviewed by a human are correct** (`data/hard/README.md`).
   Effect if wrong: HARD metrics, the main basis for the A-vs-B comparison, would be biased; the bias is likely to favour LLM systems.

## Verification

5. **Verification requires an Agent `VERIFY_ASK` followed by a Customer `VERIFY_GIVEN`; identity keywords in a customer complaint never verify** (decision 8; fixture E35).
   Effect if wrong: none expected; this matches the brief.
6. **Name confirmation alone is not verification** (guidelines 1.2).
   Effect if wrong: calls that only confirm the name would become clean, and the violation counts would fall.
7. **City-only address ("registered address city") is accepted for this dataset** (`accept_address_city: true`, decision 1).
   Effect if wrong: T02 calls would become violations; compliance is reported both ways.
8. **Partial factors (birth year only, a city not asked as the registered address) are not enough** (`accept_partial_verification: false`).
   Effect if wrong: some calls flagged as violations would be clean.
9. **Valid factors are: DOB, full address, pincode, address city, customer ID, account number, account last 4, Aadhaar last 4, PAN last 4, mobile, email, OTP** (`verification.valid_factors`).
   Effect if wrong: a factor missing from the list would be rejected and cause false violations.
10. **Read-out confirmation (the agent states the detail, the customer says yes) is not verification; those calls in the provided dataset are `uncertain=1`** (decision 4). In the HARD set, whose intent is known, `uncertain` is not used for read-outs.
    Effect if wrong: the T16 read-out call would be clean; metrics are reported with and without uncertain calls.
11. **There is no customer database: an answer is correct if the agent proceeds without rejecting it** (guidelines 1.5).
    Effect if wrong: an agent who proceeds after a wrong answer is not caught (false negatives).
12. **Rejected-answer rule: a `VERIFY_GIVEN` becomes `VERIFIED` at the next Agent turn unless that turn has `VERIFY_FAILED`** (decision 10).
    Effect if wrong: a rejection made two turns later would be missed, and disclosures in between would count as verified.
13. **One valid factor is enough, and customer-volunteered ID information counts once given** (guidelines 1.6).
    Effect if wrong: under a two-factor policy, single-factor calls would be violations.
14. **E36 rule: an evasive reply (`IDENTITY_UNCONFIRMED`) does not verify and does not block; a knowledge factor answered later verifies** (decision 9).
    Effect if wrong: under the stricter addendum A3 reading, calls with an evasive reply followed by a factor would be violations.
15. **A third party or a phone handover resets verification and blocks it until `NAME_CONFIRMED`** (decision 9; guidelines 1.9).
    Effect if wrong: a third party who supplies a factor without confirming the name would be treated as unverified; this is conservative.
16. **A factor the tagger cannot name is accepted, with the flag `unknown_factor`** (decision 11).
    Effect if wrong: a weak or invalid factor could verify a call (false negatives); the flag makes these visible in error analysis.
17. **The agent saying "Verified." is not evidence; only the customer's answer is** (guidelines 1).
    Effect if wrong: none on the provided data, where "Verified." always follows an answer.

## Sensitive information

18. **`SENSITIVE` is Agent-spoken only; customer DOBs, four-digit answers and customer IDs are `VERIFY_GIVEN`** (decision 6; enforced in `decide.py`).
    Effect if wrong: none for the task as defined; customer self-disclosure is out of scope.
19. **Loan status alone ("overdue", "bounced", "in default") is sensitive** (brief, guidelines 2).
    Effect if wrong: status-only calls (for example T13) would become clean.
20. **Agent-stated days overdue ("10 days overdue") is sensitive; other day counts are not** (decision 7).
    Effect if wrong: day counts such as "within three days" would cause false violations, or overdue counts would be missed.
21. **A generic loan-type mention ("regarding your Vehicle Loan account") is not a disclosure** (`strict_generic_mention: false`, decision 3).
    Effect if wrong: templates that name the product before verification would become violations; reported both ways.
22. **Disclosure phrased as a question, confirming the customer's amount, or answering "how much do I owe?" before verification still counts** (guidelines 2).
    Effect if wrong: these calls would be clean.
23. **Lender name, agent name, helpline, callback times, generic policy and payment instructions without a customer amount are not sensitive** (guidelines 2).
    Effect if wrong: clean calls would be flagged.

## Profanity

24. **Profane OR abusive counts, including casual swearing at a situation** (guidelines 3).
    Effect if wrong: customers swearing at the situation (for example T05, T15) would become negatives.
25. **Legitimate legal or credit warnings are not abuse; intimidation and humiliation are** (guidelines 3).
    Effect if wrong: warnings would be flagged, or intimidation missed.
26. **Quoted or reported abuse is not abuse by that speaker (`REPORTED_ABUSE`)** (guidelines 3). A-Regex deliberately ignores this (literal baseline).
    Effect if wrong: quoting speakers would be flagged.
27. **Context words (saala, kutta, ullu, standalone "bc") are weak: regex gives them confidence 0.35, below the 0.5 cut-off** (`weak_term_confidence: 0.35`).
    Effect if wrong: abusive uses of these words are missed by regex alone.
28. **Idioms such as "go fly a kite" and complaints such as "This is harassment" are not profanity** (guidelines 3).
    Effect if wrong: customer profanity would have more positives.

## System and configuration

29. **Tags below `tag_min_confidence: 0.5` are ignored by the decide layer; ML thresholds are fixed at 0.5 and not tuned** (`thresholds`, `src/eval/evaluate.py`).
    Effect if wrong: a different threshold could improve precision or recall; no tuning was done, which avoids leakage.
30. **The main LLM comparison uses `openai/gpt-oss-20b` (temperature 0, `reasoning_effort: low`), one request per transcript covering both tasks; `openai/gpt-oss-120b` is used only for a separate labelled fixture experiment.**
    Effect if wrong: LLM results would understate what a larger model can do.
31. **PII masking with typed placeholders, plus lender and product normalization, keeps the meaning the LLM needs** (`src/preprocess/mask.py`, `config/patterns/mask_entities.yaml`).
    Effect if wrong: LLM accuracy would be lower than without masking.
32. **Cascade: regex tags with confidence of at least 0.8 are final; ML probabilities in `[0.3, 0.7]` go to the LLM; no abstain band** (`REGEX_KEEP` in `src/approach_b/cascade.py`; `cascade.llm_band`, `cascade.abstain_band: null`).
    Effect if wrong: a different band changes the trade-off between F1 and the share of lines sent to the LLM; the band sweep reports this.
33. **Long calls are split into windows of about 6,000 tokens, at about 4 characters per token** (`llm.token_budget_per_window`).
    Effect if wrong: windows could exceed the model context, or verification context could be lost across windows (`chunked=true`).
34. **LLM prices are USD 0.17 / 0.36 (gpt-oss-20b) and 0.33 / 0.71 (gpt-oss-120b) per 1M input / output tokens** (`llm_pricing`; relayed by the user, pending confirmation).
    Effect if wrong: the reported cost per 1,000 calls scales by the price error.
35. **Speakers that map to `Unknown` are excluded from attribution; ties on `stime` keep list order** (`src/io/loader.py`, `config/patterns/speakers.yaml`).
    Effect if wrong: lines from unmapped speakers are ignored by both tasks.
36. **Uploads are limited to 5 MB** (`app.max_upload_mb`).
    Effect if wrong: larger valid files are rejected with a message.
