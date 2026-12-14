# Plan addendum (user update after Phase 1 EDA)

These items extend `FatakPay_Final_ClaudeCode_Prompt.md` and take precedence over it where they conflict.

## A1. EDA must measure templating (done in Phase 1)
`reports/eda.md` sections 2, 2b and 2c report: near-duplicate lines, repeated phrasings, distinct agent openers,
lender names, loan types, amount formats, non-financial numbers, and whether a simple keyword baseline would score
near-perfect.

## A2. Verification is speaker- and order-aware
Verification can only come from an **Agent ask (`VERIFY_ASK`) followed by a Customer answer (`VERIFY_GIVEN`)**.
Identity keywords ("ID", "DOB", "verify", "account number") inside a customer complaint
("You didn't ask for any ID", "You haven't verified anything") never count as verification.
These lines exist in the data (EDA 2c). **Fixture E35** covers exactly this case.

## A3. Named-borrower confirmation required
If the person on the line never confirms they are the named borrower (e.g. "Hello, is the owner of the house there?"
→ "Depends…", "Hi, looking for Amit" → "You found someone"), the call is `UNVERIFIED` for the whole call,
regardless of anything else (treated like `THIRD_PARTY` until identity is confirmed). Note that name confirmation
alone is still not verification (section 3.1); it is necessary, not sufficient. **Fixture E36.**

## A4. HARD test set (`data/hard/`, 30–40 calls)
- Stresses section 4 edge cases: Hinglish, read-out verification, failed DOB, third party, within-utterance order,
  legal warning vs threat, obfuscated profanity, non-financial numbers, spelled-out amounts.
- Drafts generated with the LLM, then **labels reviewed by the user** (call-level gold in `data/hard/labels.csv`).
- **Never used for training or threshold tuning.** Excluded from every CV fold and from `split.json`.

## A5. Two-column reporting
- Every metric is reported on both the original held-out test split and the HARD set, side by side.
- The A vs B story is told mainly on the HARD set.
- The report states plainly that the provided data is synthetic, templated and easier than real calls.

## Phase impact
- Phase 2: add fixtures E35, E36.
- Phase 3: generate the HARD set drafts (after the blind subset), then STOP for user label review.
- Phase 6: `make eval` produces `original_test` and `hard` columns for every table.

## Decisions after Phase 1 (user, 2026-12-14)
1. **City-only address is accepted** for this dataset: `accept_address_city: true`. Dataset-specific assumption;
   compliance metrics are reported both ways; production should require a stronger factor.
2. **Split by template.** Leave-one-template-out CV over the 16 skeletons; test templates are never seen in training.
   A naive call-ID split is reported side by side to quantify template leakage (a report finding).
   The HARD set is the true final test.
3. **Generic loan-type mention:** `strict_generic_mention: false` by default, reported both ways. Production note:
   revealing that a loan exists to an unverified listener is a privacy risk.
4. **Read-out ID** ("customer ID ending with 4412" → "that is mine") is NOT verification. Those calls get
   `uncertain=true` in gold; metrics reported with and without uncertain calls.
5. Python 3.13, exact pins (especially scikit-learn). README tells users to pick Python 3.13 in Streamlit Cloud.
6. Customer-spoken DOBs, bare 4-digit answers and CIDs are `VERIFY_GIVEN`, never `SENSITIVE`. `SENSITIVE` is
   agent-spoken only (enforced in `decide.py`, unit-tested).
7. Agent-stated days overdue ("10 days overdue") is `SENSITIVE` (loan status); other day counts are not.
8. Review files are grouped by template; blind subset = 15 calls spread across templates.

## Implementation of A3 (named borrower)
Two extra utterance tags (customer-side): `NAME_CONFIRMED` (customer affirms being the named borrower) and
`IDENTITY_UNCONFIRMED` (evasive or non-committal reply, e.g. "You found someone", "Depends…", "Maybe. Who wants to know?").
`IDENTITY_UNCONFIRMED` and `THIRD_PARTY` block verification until `NAME_CONFIRMED`; a factor given while blocked does not verify.
Name confirmation alone is still not verification.
