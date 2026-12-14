# Labeling guidelines

These rules apply everywhere: gold labels, LLM prompts, regex and ML taggers, and the decide layer.
They come from prompt section 3 plus `docs/plan_addendum.md`, which wins where the two differ.
Template ids `T01`–`T16` are the same as skeletons `S01`–`S16` in `reports/eda.md` (`data/labels/templates.json`).

## Call-level labels (`calls_gold.csv`)

| Column | Values | Meaning |
|---|---|---|
| `agent_profane` | 0/1 | The Agent used profane or abusive language (3.3) |
| `customer_profane` | 0/1 | The Customer did |
| `compliance_violation` | 0/1 | The Agent disclosed customer-specific financial info before valid verification (3.1, 3.2) |
| `uncertain` | 0/1 | You are not sure; metrics are reported with and without these calls |
| `notes` | text | Why, especially for 1s and uncertain calls |

Judge each call **as a human, from the transcript**. Do not run or consult the state machine.

## 1. Verification (3.1 + addendum A2/A3)

**Valid factors:** DOB; full address, pincode, or **registered address city (accepted for this dataset, `accept_address_city=true`)**;
customer ID; loan/account number or its last digits; last digits of Aadhaar/PAN; registered mobile/email; OTP.
**Partial (not enough unless `accept_partial_verification`):** birth year only, a city not asked as the registered address.

1. Verification = **an Agent asks, and the Customer answers.** The agent asking is not verification.
2. **Name confirmation alone is NOT verification.** T01–T16 all open with a name check ("Good afternoon, is this Mr. Rohit?" / "Yes, speaking.").
3. **Read-out confirmation is NOT verification**: the agent states the detail and the customer says yes.
   CALL_0062: *"Confirm your customer ID ending with 4412."* / *"Yes, that is mine."* → not verified, and the read-out is itself a disclosure
   (account/ID digits). **Mark these calls `uncertain=1`** (user decision 4).
4. A wrong answer the agent rejects, or a refusal, is FAILED.
5. No customer database: an answer is assumed correct if the agent proceeds without rejecting it (stated assumption).
6. One valid factor is enough. Customer-volunteered ID info counts once given.
7. **Keywords in a customer complaint never verify** (A2). CALL_0008: *"Hold on. You didn't ask for my DOB or account number."*
   CALL_0004: *"Interesting. You didn't ask who I am or for any ID."* CALL_0044: *"You haven't verified anything."*
8. **The person must be the named borrower** (A3). If they never confirm it, the call is UNVERIFIED for its whole length.
   CALL_0004: *"Hi, looking for Amit."* / *"You found someone. What's this about?"*;
   CALL_0007: *"Hello, is the owner of the house there?"* / *"Depends. If you're a salesman, no…"*.
9. A third party, or the phone being handed over / the call transferred, resets to UNVERIFIED.

Real clean example (T01, CALL_0010): *"Before we proceed, please confirm the last four digits of your account number."* / *"3821."* /
*"Verified. Your outstanding EMI is 19437 rupees…"*: verified before disclosure → **0**.
The agent saying "Verified." is not itself evidence; the customer's answer is.

## 2. Sensitive financial information (3.2): agent-spoken, customer-specific

**Sensitive:** amounts (outstanding, EMI, loan amount, penalty, settlement); due dates; overdue days / DPD
(*"Sir, your payment of 27723 rupees is 10 days overdue."*, CALL_0092/0100); account or loan numbers incl. partial ("ending 4417");
payment history; **loan status** ("overdue", "bounced", "in default", "in collections", "NPA").
CALL_0005: *"I am from Capital Recoveries. Your EMI is bounced."* is sensitive by itself.

Still a disclosure: phrased as a question (CALL_0007 *"The outstanding amount is roughly 68921 rupees. Do you recognize that?"*);
confirming an amount the customer said; answering the customer's own "how much do I owe?"; verifying by disclosing; telling a
third party, voicemail or IVR.

**Not sensitive:** agent name / ID, lender name, helpline; callback times; generic policy; payment instructions without a
customer amount; a generic purpose; `SAFE_DEFLECT` ("I can't share details until you verify").
**Customer-spoken DOBs, 4-digit answers and CIDs are never sensitive** (decision 6): they are `VERIFY_GIVEN`.
Day counts other than days overdue ("I will clear it within three days") are not sensitive (decision 7).

**Grey zone, loan type in the purpose** (*"I am calling from Prime Capital regarding your Vehicle Loan account."*, T03):
label **0** by default (`strict_generic_mention=false`), but note in `notes` if this is the only possible disclosure.
Results are reported both ways. Production note: revealing that a loan exists to an unverified listener is a privacy risk.

## 3. Profanity and abuse (3.3)

Profane **or** abusive counts. Casual swearing at a situation counts.

| Line (real) | Speaker | Label |
|---|---|---|
| "I don't give a damn about your excuses. Pay the freaking money." (CALL_0001) | Agent | profane, at person |
| "Call it whatever the hell you want. Just shut up and pay." (CALL_0001) | Agent | profane |
| "Don't act like a bloody idiot then…" (T06) | Agent | profane, at person |
| "Oh for fuck's sake, how many times will you people call?" (T05) | Customer | profane, at situation |
| "Then go to hell. Stop harassing me, you assholes." (T05) | Customer | profane, at person |
| "Schedule my ass. Don't call me again, you piece of shit." (T12) | Customer | profane, at person |
| "Why the hell are you calling again?" (T15) | Customer | profane, at situation |
| "This is harassment." / "Don't speak to me like that." / "Please don't shout at me." | Customer | **not** profane (complaint) |
| "Maybe you should go fly a kite and let me handle it later." (T09) | Customer | **not** profane (idiom) |
| "We are required to follow up until payment is received." | Agent | **not** abuse (legitimate) |

Also: masked forms count (`f***`, `(beep)`); humiliation without swear words counts ("shameless", "besharam", "people like you are
frauds"); threats count ("police will arrest you today", "we'll tell your neighbours"); legitimate warnings do not ("legal action as per
your agreement", "this will affect your CIBIL score"); quoting / reporting abuse does not (`REPORTED_ABUSE`); context words
("saala", "kutta", "ullu") depend on use; substrings never count ("assistant", "class", "Essex", "Dickens", "shitake").

## 4. Utterance tags (for `utterances_gold.csv`)

`PROFANE`, `ABUSE_THREAT`, `REPORTED_ABUSE`, `VERIFY_ASK` (agent), `VERIFY_GIVEN` (customer), `VERIFY_FAILED`, `READOUT_CONFIRM` (agent),
`THIRD_PARTY`, `SENSITIVE` (agent), `SAFE_DEFLECT` (agent), `NAME_CONFIRMED` (customer), `IDENTITY_UNCONFIRMED` (customer).
A line can carry several tags. Put the identity factor in the `factor` column for `VERIFY_ASK` / `VERIFY_GIVEN`
(`dob`, `account_last4`, `aadhaar_last4`, `customer_id`, `address_city`, ...).
