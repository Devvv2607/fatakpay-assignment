---
title: "Loan Collection Call Analysis: Profanity and Privacy Compliance Detection"
author: "Dev Mittal"
date: "2026-12-14"
---

# Loan Collection Call Analysis: Profanity and Privacy Compliance Detection

| Item | Value |
|---|---|
| Author | Dev Mittal |
| Date | 2026-12-14 |
| Repository | https://github.com/Devvv2607/fatakpay-assignment |
| App | TBD (Streamlit Community Cloud) |

## Executive summary

_Pending: generated after evaluation (Phase 6)._

## 1. Solution architecture

Seven systems were built in two architectures. In Approach A, each method (regex, ML, LLM) reads the call and returns the final verdict. In Approach B, a swappable tagger labels each utterance and one shared, unit-tested function in code makes the verdict, so the three methods differ only in how they label lines.

Both approaches share the loader (`src/io/loader.py`), the output type (`DetectionResult` in `src/core/types.py`) and the entry point `src/systems.py::run(call, task, approach, method)`. The tasks are `profanity` (Agent and Customer flagged separately) and `compliance` (Agent disclosed customer-specific financial information before identity verification).

Table 1. The seven systems.

| System | Architecture | Decision maker | Confidence type |
|---|---|---|---|
| A-Regex | A, end-to-end | Call-level keyword rules (`src/approach_a/regex.py`) | Heuristic rule strength |
| A-ML | A, end-to-end | Call-level TF-IDF + logistic regression (`src/approach_a/ml.py`) | Calibrated probability (CalibratedClassifierCV) |
| A-LLM | A, end-to-end | LLM verdict on the whole masked transcript (`src/approach_a/llm.py`) | LLM self-reported, uncalibrated |
| B-Regex | B, tag then decide | Regex tagger + `decide.py` | Heuristic rule strength |
| B-ML | B, tag then decide | Utterance ML tagger + `decide.py` | Calibrated probability |
| B-LLM | B, tag then decide | LLM tagger + `decide.py` | LLM self-reported, uncalibrated |
| B-Cascade | B, tag then decide | Regex, then ML, then LLM on uncertain lines; `decide.py` | Mixed (per-tag source) |

Source: `src/approach_b/pipeline.py` (`CONFIDENCE_TYPE`), `src/approach_a/*.py` (`CONF_TYPE`).

### 1.1 Approach A: three independent end-to-end detectors

Approach A is what the brief asks for literally: each method makes the call-level decision itself. A-ML is deliberately order-blind, which makes it the baseline that shows what is lost without utterance order.

```mermaid
flowchart LR
    IN[Call JSON] --> L[Loader: schema fixes, speaker map, sort by stime]
    L --> R[A-Regex: keyword lists per speaker; first sensitive hit before first verification hit]
    L --> M[A-ML: TF-IDF + calibrated LR on Agent text, Customer text, whole call]
    L --> MASK[PII masking] --> LLM[A-LLM: whole transcript, LLM returns verdicts, evidence, confidence]
    R --> OUT[DetectionResult]
    M --> OUT
    LLM --> V[Validate JSON, indices, quotes] --> OUT
```

Figure 1. Approach A. Each branch returns the final verdict independently.

### 1.2 Approach B: label each line, decide in code

Approach B separates labeling from deciding. Layers 1, 3 and 4 are shared; only Layer 2 changes between B-Regex, B-ML and B-LLM, so differences in results come from labeling quality alone.

```mermaid
flowchart TB
    IN[Call JSON] --> L1
    subgraph L1[Layer 1: Clean]
        LD[Schema validation and auto-fixes with warnings] --> SO[Sort by stime, speaker normalization]
        SO --> NO[Text normalization: case, repeats, leetspeak, spaced letters, mask markers]
        NO --> MV[Merged views of adjacent same-speaker lines]
    end
    L1 --> L2
    subgraph L2[Layer 2: Tag every utterance, swappable]
        TR[Regex tagger]
        TM[ML tagger]
        TL[LLM tagger on masked text]
    end
    L2 --> L3
    subgraph L3[Layer 3: Decide in code, decide.py]
        DP[Profanity: per-speaker aggregation]
        DC[Compliance: verification state machine]
    end
    L3 --> OUT[DetectionResult with evidence and state trace]
    subgraph L4[Layer 4: Cascade, production mode]
        C1[Regex tags with confidence at least 0.8 are final] --> C2[ML tags the rest]
        C2 --> C3{ML probability in llm_band?}
        C3 -- no --> C5[Keep ML tag]
        C3 -- yes --> C4[LLM tags those lines]
        C4 -- LLM unavailable --> C6[Keep ML tags, degraded = true]
    end
    L2 -. cascade mode .-> L4
    L4 --> L3
```

Figure 2. Approach B. The LLM never returns a call verdict in this architecture.

The tags are `PROFANE`, `ABUSE_THREAT`, `REPORTED_ABUSE`, `VERIFY_ASK`, `VERIFY_GIVEN`, `VERIFY_FAILED`, `READOUT_CONFIRM`, `THIRD_PARTY`, `SENSITIVE`, `SAFE_DEFLECT`, `NAME_CONFIRMED` and `IDENTITY_UNCONFIRMED` (`TagLabel` in `src/core/types.py`). Each tag carries a confidence, a character span on the original text and attributes such as `factor`, `target`, `generic` and `masked`.

### 1.3 Compliance state machine

The compliance verdict is a deterministic walk over utterances in time order, and over tag spans in character order within an utterance. Figure 3 matches `decide_compliance` in `src/approach_b/decide.py`.

```mermaid
stateDiagram-v2
    [*] --> UNVERIFIED
    state "VERIFYING (answer pending)" as PENDING
    UNVERIFIED --> VERIFYING: Agent VERIFY_ASK
    UNVERIFIED --> VERIFYING: Agent READOUT_CONFIRM
    VERIFYING --> PENDING: Customer VERIFY_GIVEN with accepted factor, not blocked, not a read-out reply
    UNVERIFIED --> PENDING: Customer volunteers VERIFY_GIVEN with accepted factor, not blocked
    PENDING --> VERIFIED: next Agent turn without VERIFY_FAILED
    PENDING --> UNVERIFIED: next Agent turn with VERIFY_FAILED
    VERIFYING --> UNVERIFIED: VERIFY_FAILED
    VERIFIED --> UNVERIFIED: VERIFY_FAILED
    VERIFYING --> UNVERIFIED: THIRD_PARTY sets block
    PENDING --> UNVERIFIED: THIRD_PARTY sets block
    VERIFIED --> UNVERIFIED: THIRD_PARTY sets block
    note right of UNVERIFIED
        Block set by THIRD_PARTY is cleared only by NAME_CONFIRMED.
        While blocked, VERIFY_GIVEN is ignored with a note.
        IDENTITY_UNCONFIRMED adds a note and does not block.
    end note
    note right of VERIFIED
        Any Agent SENSITIVE span while the state is not VERIFIED
        is recorded as a violation. Violations are never removed.
        Generic loan-type mentions count only if strict_generic_mention.
    end note
```

Figure 3. Compliance state machine as implemented. "VERIFYING (answer pending)" is shown separately for clarity; in the state trace it appears as `VERIFYING`.

Rules that the diagram compresses:

1. Only allowed speakers carry each tag. `SENSITIVE`, `VERIFY_ASK`, `READOUT_CONFIRM` and `SAFE_DEFLECT` are Agent-only; `VERIFY_GIVEN`, `NAME_CONFIRMED` and `IDENTITY_UNCONFIRMED` are Customer-only. Tags on the wrong speaker are dropped with a note (`ALLOWED_SPEAKERS`).
2. A pending answer is resolved at the next Agent turn: it becomes `VERIFIED` unless that turn carries `VERIFY_FAILED`.
3. `READOUT_CONFIRM` never verifies. The customer's "yes" to a read-out is consumed without effect and a PII-exposure note is added.
4. A `VERIFY_GIVEN` whose factor the tagger could not name is accepted and the decision gets the flag `unknown_factor`.
5. A partial factor (for example birth year) is rejected unless `accept_partial_verification` is true; city-only address is accepted when `accept_address_city` is true.
6. Profanity is decided separately (`decide_profanity`): a speaker is flagged if any of their lines has `PROFANE` or `ABUSE_THREAT` at or above `tag_min_confidence`, unless the span overlaps a `REPORTED_ABUSE` span on the same line.

## 2. Design decisions

Approach B was chosen as the main design because it keeps every verdict auditable, lets the labeler change without changing the decision rules, and puts the rules in code that the fixture suite tests. The remaining decisions fit the solution to the provided data and the free-tier LLM budget, and each dataset-specific one is reported both ways where it can change a label.

Table 2. Design decisions, rationale and trade-offs.

| # | Decision | Rationale | Trade-off |
|---|---|---|---|
| 1 | Build Approach B (tag, then decide in code) next to Approach A | Every verdict has a state trace and cited lines; labelers are swappable; rules live in `decide.py` and are unit-tested | Needs utterance-level labels and more code than A |
| 2 | Twelve utterance tags (Section 1.2) | Covers the traps found in EDA and the brief: read-out, third party, evasive reply, quoted abuse, safe deflection | More labeling effort per utterance |
| 3 | `SENSITIVE` is Agent-only | Customer DOBs, four-digit answers and customer IDs are verification answers, not disclosures (CLAUDE.md decision 6) | A customer reading out their own balance is never flagged; correct for the task definition |
| 4 | Splits grouped by template | EDA found 16 call skeletons; a random split puts near-identical calls in train and test | Fewer effective training examples; CV has one fold per training template |
| 5 | City-only address accepted (`accept_address_city: true`) | Template T02 verifies with "registered address city" only; accepted for this dataset (decision 1) | Weaker than production needs; compliance reported both ways |
| 6 | `strict_generic_mention: false` | "Regarding your Vehicle Loan account" names a product, not a customer figure (decision 3) | Reveals that a loan exists; reported both ways |
| 7 | Read-out confirmation is not verification; those calls are `uncertain=1` | The customer only says "yes" to details the agent stated (decision 4) | Metrics reported with and without uncertain calls |
| 8 | E36 rule: an evasive reply does not verify and does not block; a later knowledge factor verifies | Matches the reviewer's ruling on evasive replies (decision 9) | A third party who knows the factor would pass (see Section 8) |
| 9 | Rejected-answer rule: a `VERIFY_GIVEN` becomes `VERIFIED` at the next Agent turn unless that turn has `VERIFY_FAILED` | No customer database; the agent proceeding is the only signal of a correct answer (decision 10) | An agent who proceeds after a wrong answer is not caught |
| 10 | Unknown factor accepted with flag `unknown_factor` | Avoids false violations when the tagger misses the factor type (decision 11) | Can accept a weak factor; the flag surfaces it in error analysis |
| 11 | PII masking plus lender and product normalization before any LLM call | Privacy (rigor rule 10); templated calls then share one cached prompt, so the 100 provided calls collapse to 16 unique prompts | The LLM cannot see lender or product names; typed placeholders keep the meaning |
| 12 | Free-tier LLM: `openai/gpt-oss-20b` on Groq for the main comparison, one request per transcript covering both tasks; `openai/gpt-oss-120b` only for a separate labelled fixture experiment | `llama-3.3-70b-versatile` was not available to the key; the free tier allows 100 requests per day and 8K tokens per minute per model | Smaller model in the main comparison; one combined request couples both tasks to one response |
| 13 | No torch in the deployed requirements | Streamlit Community Cloud runs on CPU with about 1 GB RAM; TF-IDF + logistic regression fits | No transformer embeddings in the app; they remain an optional experiment |
| 14 | Template labeling: humans label one representative per template plus flagged calls; labels propagate | The naive keyword verdict is constant within every template (`reports/template_check.md`) | A within-template variation would be missed; checked by the constancy report |

Source: `CLAUDE.md` (decisions 1–13), `config/settings.yaml`, `config/patterns/mask_entities.yaml`, `reports/eda.md`, `reports/template_check.md`, `reports/llm_plan.txt`.

## 3. Implementation per method

Each method is described by input, mechanism, output and confidence type. Strengths and limits below are known from the design; measured performance is in Sections 5 and 6.

### 3.1 A-Regex

A-Regex is the literal keyword baseline.

- **Input:** cleaned call; text normalized with `normalize(text, leet=True)`.
- **Profanity:** lexicon terms from `config/lexicons/*.yaml` (English, Hinglish, masked forms, threats, humiliation), matched per speaker with letter-repeat tolerant, word-bounded patterns. Allowlisted tokens never count; weak context words get low confidence and cannot flag a speaker alone. Quoted or reported abuse is deliberately not handled.
- **Compliance:** violation if the first Agent sensitive-keyword hit comes before the first verification-keyword hit from any speaker, or if no verification keyword appears.
- **Output:** per-speaker verdicts, evidence lines and spans.
- **Confidence:** heuristic rule strength.
- **Known limits:** speaker-blind and order-only for compliance, so a customer complaint that mentions "DOB" (E35) or a read-out (E18) can count as verification.

### 3.2 A-ML

A-ML is an order-blind call-level classifier, kept as the baseline for the A-vs-B ML ablation.

- **Input:** three texts per call: all Agent text concatenated, all Customer text concatenated, and the whole call with speaker-prefixed lines.
- **Models:** `profanity_agent`, `profanity_customer` and `compliance`, each TF-IDF (word 1–2 grams + `char_wb` 2–5 grams) and `LogisticRegression(class_weight="balanced")`.
- **Output:** per-task verdict at threshold 0.5. Evidence lines are the utterances that score highest under the same model; they explain, they do not decide.
- **Confidence:** calibrated probability.
- **Known limits:** a bag of n-grams cannot distinguish "verified, then disclosed" from "disclosed, then verified".

### 3.3 A-LLM

A-LLM sends the whole masked transcript to the LLM in one request and takes its verdicts for both tasks as given.

- **Input:** `[idx] Speaker: masked text` lines wrapped in `<transcript>` delimiters.
- **Prompt:** `prompts/a_llm_combined.md` (`a-llm-combined-v1`): role, security instruction, definitions from the labeling guidelines, few-shot examples of the traps, and a strict JSON output schema with a `profanity` object (Agent and Customer) and a `compliance` object. One request covers both tasks; the second task for the same call is a cache hit.
- **Output:** verdict, per-speaker severity and target (profanity), `verified_at_idx` (compliance), evidence items with index, verbatim quote and reason, and a confidence.
- **Validation (E33):** JSON is extracted from fences or prose; indices must be in range and on the right speaker; quotes are relocated in the original text; invalid evidence is dropped with a warning. Unparseable output gives a degraded negative result with a warning.
- **Long calls:** overlapping windows of utterances within `token_budget_per_window`; verdicts are OR-ed and `chunked=true`.
- **Confidence:** self-reported, uncalibrated.

### 3.4 B-Regex

B-Regex is a rule-based utterance tagger; the verdict comes from `decide.py`.

- **Profanity rules:** the same lexicons as A-Regex, plus masked forms (`attrs.masked`), weak words at `weak_term_confidence` (below `tag_min_confidence`, so they are ignored by the decide layer), threats and humiliation unless they overlap a legitimate warning, and `REPORTED_ABUSE` spans that suppress overlapping profanity. Merged views of adjacent same-speaker lines catch words split across lines (E08).
- **Compliance rules:** Agent `VERIFY_ASK {factor}`, `READOUT_CONFIRM`, `SENSITIVE {kind, generic}`, `SAFE_DEFLECT`, `VERIFY_FAILED`, `THIRD_PARTY`. Customer `VERIFY_GIVEN {factor}` only when the line answers the preceding ask with something shaped like the factor (date, digits, customer ID, one-word city) or volunteers an ID. Complaint lines never verify (E35). "N days overdue" said by the agent is `SENSITIVE` (decision 7).
- **Spans:** on the original text, so the decide layer can order events within one utterance (E22).
- **Confidence:** heuristic rule strength.
- **Known limits:** every new phrasing needs a pattern; Hinglish coverage is limited to the configured lexicons.

### 3.5 B-ML

B-ML is a multi-label utterance classifier with one calibrated model per tag.

- **Input text:** `"<speaker> || <previous utterance> || <current utterance>"`. The `context=False` ablation drops the previous utterance.
- **Features:** one shared TF-IDF space, word 1–2 grams and `char_wb` 2–5 grams. Character n-grams give some tolerance to spelling variants.
- **Classifier:** one `LogisticRegression(class_weight="balanced")` per tag (one-vs-rest).
- **Attributes:** `factor`, `kind`, `generic` and `target` come from the regex helpers in `config/`, not from separate classifiers.
- **Spans:** the regex span for the same label on the same line when one exists, otherwise the whole utterance.
- **Confidence:** calibrated probability (also stored in `attrs["prob"]`).
- **Known limits:** tags with a single class in training are never emitted (recorded in `model.notes`); the vocabulary is that of 16 templates.

### 3.6 B-LLM

B-LLM asks the LLM for utterance tags only; it never returns the call verdict.

- **Prompt:** `prompts/b_llm_tagger.md` (`b-llm-tagger-v1`): role, security instruction, tag definitions, a few-shot "traps" section, delimiter-wrapped masked transcript, JSON schema with utterance indices, quotes and attributes.
- **Validation (E33):** fences and prose stripped; unknown labels, bad indices and wrong-speaker tags dropped and logged; spans relocated from the verbatim quote, otherwise the whole utterance.
- **Long calls:** overlapping windows with global indices; tags merged by `(idx, label)` keeping the highest confidence; `chunked=true`.
- **Confidence:** self-reported, uncalibrated.

### 3.7 B-Cascade

B-Cascade sends only uncertain utterances to the LLM.

1. B-Regex runs first; tags with confidence of at least 0.8 (`REGEX_KEEP`) are final.
2. B-ML tags every utterance; its tags fill `(idx, label)` pairs not fixed by regex.
3. Utterances where any ML tag probability falls in `cascade.llm_band` (default `[0.3, 0.7]`) are uncertain. The whole call goes to B-LLM for context, with exactly the B-LLM request (same cache key), but LLM tags replace ML tags only on the uncertain lines.
4. An optional `abstain_band` adds a "needs human review" warning (default off).
5. If the LLM is unavailable, the ML tags are kept and `degraded=true` is shown.

Confidence is mixed: each tag keeps the confidence type of its source.

### 3.8 ML methodology (A-ML and B-ML)

The ML protocol is built to avoid template leakage: models are retrained inside every fold and the test templates are never seen in training.

Table 3. ML protocol.

| Step | A-ML | B-ML |
|---|---|---|
| Dataset preparation | One row per call; labels from `calls_gold.csv` | One row per utterance; tag columns from `utterances_gold.csv` |
| Feature engineering | TF-IDF word 1–2 + `char_wb` 2–5 grams on concatenated speaker or call text | Same TF-IDF on speaker + previous + current utterance |
| Model selection | Logistic regression with balanced class weights | One logistic regression per tag, balanced class weights |
| Calibration | `CalibratedClassifierCV(method="sigmoid")`, `cv = min(3, smallest class count)`; uncalibrated if the smallest class has fewer than 2 examples; constant model if one class | Sigmoid, `cv=3`, when a tag has at least 3 positives and 3 negatives; otherwise raw LR probability; single-class tags skipped |
| Threshold | Fixed at 0.5, not tuned | Fixed at 0.5 (`tag_min_confidence`), not tuned |
| Training methodology | Leave-one-template-out CV over training templates; retrain per fold | Same |
| Final test | Frozen test templates in `split.json`, used once | Same |
| Leakage check | Naive call-ID split (`StratifiedKFold(5)` over training calls) | Same |

Source: `src/train/train_a_ml.py`, `src/approach_b/taggers/ml_tagger.py`, `src/annotation/split.py`, `src/eval/evaluate.py`.

Logistic regression was chosen because the data is small (100 calls, 16 templates), it trains in seconds per fold, its probabilities calibrate well with a sigmoid, its weights can be inspected, and it runs on the CPU-only deployment target. Class weights handle the class imbalance without resampling.

### 3.9 LLM methodology (A-LLM, B-LLM, cascade stage)

The LLM is used through one provider abstraction with caching, logging and strict output validation.

- **Provider and model:** Groq, OpenAI-compatible chat API (`src/llm/client.py`). `openai/gpt-oss-20b` for the main comparison; `openai/gpt-oss-120b` only for a separate labelled fixture experiment. Temperature 0, JSON mode, `reasoning_effort: low`, one retry on invalid JSON, exponential backoff on HTTP 429 and 5xx; evaluation runs are sequential under the 8K tokens per minute limit.
- **Prompt design:** versioned prompts in `prompts/*.md` with a `version:` header, never inlined in code. Each prompt has a role, a security section stating that transcript text is data and not instructions (E32), the labeling definitions, few-shot examples covering the traps (name-only check, complaint keywords, read-out, loan status alone, safe deflection), the transcript inside `<transcript>` delimiters, and a strict JSON schema with utterance indices and verbatim quotes.
- **Privacy:** digits, amounts, dates, names and ID numbers are replaced with typed placeholders (`[AMOUNT]`, `[DATE]`, `[ACCT_LAST4]`, `[CUSTOMER_ID]`, `[NAME]`, `[NUMBER]`, ...) by `src/preprocess/mask.py`; lender names and loan products become `[LENDER]` and `[PRODUCT]`.
- **Caching:** responses are cached on disk by `(model, prompt version, input hash)` (`src/llm/cache.py`), so evaluation reruns are free. Every call is logged with model, prompt version, request hash, item id, tokens, latency, retries and cache hit (`data/cache/llm_calls.jsonl`).
- **Cost formula:** cost per 1,000 calls = 1000 × (mean tokens in × input price + mean tokens out × output price) / 10^6, using measured mean tokens per call; reasoning tokens are billed as output.
- **Failure handling (E34):** no key or provider down raises `LLMUnavailable`; A-LLM and B-LLM show a clear message, the cascade falls back to ML with `degraded=true`, and the app does not crash.

Table 4. Configured LLM prices.

| Model | Input (USD per 1M tokens) | Output (USD per 1M tokens) |
|---|---|---|
| openai/gpt-oss-120b | 0.33 | 0.71 |
| openai/gpt-oss-20b | 0.17 | 0.36 |

Source: `config/settings.yaml` (`llm_pricing`; source recorded as groq.com/pricing relayed by the reviewer, pending confirmation in the Groq console).

LLM limitations known before evaluation: confidences are self-reported and uncalibrated; the free tier limits how many calls can be scored per day; outputs can change when the provider updates a model; masking removes values the model might otherwise use (for example, whether a read-out ID matches).

## 4. Dataset preparation and labeling

The provided data is synthetic, English-only and built from 16 call templates, so labeling was organised by template and a separate HARD set was built for a meaningful comparison. Gold labels are human judgments made from the transcript, never derived by running the state machine.

### 4.1 EDA findings

Table 5. Dataset volume and language.

| Metric | Value |
|---|---|
| Calls | 100 |
| Utterances | 790 |
| Speaker values (utterances) | Agent 455, Customer 335 |
| Utterances per call (min / median / max) | 6 / 8.0 / 10 |
| Distinct call skeletons (templates) | 16 |
| Largest template | 17 calls |
| Utterances whose line template occurs more than once | 783 of 790 (99%) |
| Utterances with Devanagari or any non-ASCII character | 0 |
| Masked or obfuscated profanity | 0 |
| Schema / timing anomalies | 0 |

Source: `reports/eda.md` (sections 1, 2, 2b, 3).

Table 6. Would a naive keyword rule fit the data?

| Check | Value |
|---|---|
| Templates where the naive keyword verdict is identical for every call | 16 of 16 |
| Distinct line templates containing a profanity keyword | 13 |
| Distinct line templates containing a disclosure keyword | 19 |
| Calls where a speaker-blind rule would see its first verification keyword in a customer line | 12 |

Source: `reports/eda.md` (section 2c), `reports/template_check.md`.

Three consequences follow. First, the effective sample size is 16 templates, not 100 calls. Second, a random split leaks templates between train and test. Third, a regex tuned on this data fits it almost by construction, so the provided data cannot separate the methods well; the HARD set exists for that reason.

### 4.2 Labeling process

```mermaid
flowchart LR
    G[Labeling guidelines] --> B[Blind subset: 15 calls labelled before any pre-label]
    B --> P[LLM pre-labels: 16 template representatives, masked]
    P --> R[Human review of utterance tags and call labels]
    R --> T[Propagate labels to every call of the template]
    T --> GOLD[calls_gold.csv, utterances_gold.csv]
    GOLD --> S[Freeze split.json]
    GOLD --> AG[Agreement: blind vs final, LLM vs human]
```

Figure 4. Labeling workflow.

1. **Guidelines:** `docs/labeling_guidelines.md` defines verification, sensitive information and profanity with real examples from the data, plus the utterance tags.
2. **Blind subset:** 15 calls, one per template with T08 excluded (`data/labels/blind_calls.csv`), labelled at call level before any pre-label was shown or generated for those calls. Blind-vs-final agreement measures whether the pre-labels biased the reviewer.
3. **LLM pre-labeling:** one representative call per template (16), PII-masked, tagged with `prompts/prelabel.md` (`prelabel-v1`). Representatives were chosen outside the blind subset where the template allowed; T16, whose only call is blind, was pre-labelled after the blind labels were saved.
4. **Human review:** the reviewer corrects the utterance tags and sets call-level labels and the `uncertain` flag.
5. **Template propagation:** labels of the representative propagate to the other calls of its template (decision 12). This is valid because the naive verdict is constant within every template (Table 6).
6. **Gold files:** `data/labels/calls_gold.csv` and `data/labels/utterances_gold.csv`.

Agreement scores (Cohen's kappa per label, blind vs final; per-tag kappa and labels changed, LLM vs human) are computed by `src/annotation/agreement.py`.

_Pending: agreement scores generated after gold labels are frozen._

### 4.3 HARD evaluation set

The HARD set is the true final test. It contains 35 calls that stress cases the provided data lacks, and it is never used for training, tuning or threshold selection.

Transcripts and draft labels were drafted by an LLM (Claude) from a theme list, applying the `CLAUDE.md` decisions and the labeling guidelines; the reviewer then ruled on the flagged cases. Sentences are new text, not copied from the unit-test fixtures. Themes include Hinglish (Latin and Devanagari), Hinglish amounts, read-out and failed verification, third parties and hand-overs, within-utterance order, complaints that mention ID, evasive replies, threats versus legal warnings, obfuscated and Hinglish profanity, substrings, reported abuse, non-financial numbers, status-only disclosure, generic mentions and a prompt-injection line.

Table 7. HARD set label distribution (35 calls).

| Label | Positive (calls) | Negative (calls) | Share positive |
|---|---|---|---|
| agent_profane | 7 | 28 | 0.200 |
| customer_profane | 4 | 31 | 0.114 |
| any_profane | 10 | 25 | 0.286 |
| compliance_violation | 17 | 18 | 0.486 |
| uncertain | 1 | 34 | 0.029 |

Source: `data/hard/README.md` (Table 1), generated by `data/hard/build_hard.py`.

### 4.4 Edge-case fixtures

Every method runs on 39 hand-written fixtures in `tests/fixtures/edge/`, each with an expected output in `expected.json`.

Table 8. Fixture groups.

| Group | Fixture IDs | Fixtures |
|---|---|---|
| Input and schema | E01–E08, E03b | 9 |
| Profanity | E09–E11, E12a, E12b, E13–E15 | 8 |
| Compliance | E16–E31 | 16 |
| LLM and system | E32–E34 | 3 |
| Plan addendum (complaint keywords, named borrower) | E35, E36, E36b | 3 |
| Total | | 39 |

Source: `tests/fixtures/edge/expected.json`; built by `tests/fixtures/build_fixtures.py`.

### 4.5 Splits

Three evaluations use different splits, chosen to measure generalisation to unseen templates and the size of template leakage.

Table 9. Evaluation splits.

| Split | Definition | Purpose |
|---|---|---|
| Frozen test templates | Whole templates (about 20% of calls), chosen so each label has positives in test where possible; seeded | Final held-out test on the provided data, used once |
| Leave-one-template-out CV | One fold per training template; models retrained per fold | Mean ± std across folds |
| Naive call-ID split | `StratifiedKFold(5)` over training calls, ignoring templates | Quantifies template leakage |
| HARD set | 35 separate calls | True final test; never trained or tuned on |

Source: `src/annotation/split.py`, `src/eval/evaluate.py`, `data/hard/README.md`. Split sizes are recorded in `data/labels/split.json` when frozen.

## 5. Experimental results

_Pending: generated after evaluation (Phase 6)._

## 6. Comparative analysis

_Pending: generated after evaluation (Phase 6)._

## 7. Production recommendation

_Pending: generated after evaluation (Phase 6)._

## 8. Edge cases considered

Thirty-nine edge cases are built as fixtures and run against every method (Table 8); the pass/fail grid is generated by the evaluation. The cases in Table 10 are documented only, because the dataset lacks the inputs or metadata needed to build them; the right column states how a production system would handle each.

### 8.1 Fixture pass/fail grid

_Pending: generated after evaluation (Phase 6)._

### 8.2 Documented-only edge cases

Table 10. Edge cases not built, with the production handling.

| Edge case | Why not built | How production would handle it |
|---|---|---|
| Diarization errors (customer line labelled Agent) | Transcripts carry speaker labels only; no audio | Use diarization confidence from the ASR; flag lines where the text contradicts the role (an "Agent" line answering an ID question); route low-confidence attribution to review instead of flagging the agent |
| Overlapping speech | `stime`/`etime` do not overlap in the data | Order by start time, keep both lines, and treat a disclosure that overlaps a verification answer as unverified until the answer completes |
| Non-UTF8 encodings | All provided files are UTF-8 | Detect encoding on upload, decode with a fallback, and reject with a clear message if decoding fails |
| Very large files | Calls have 6–10 utterances | Enforce an upload size limit (`app.max_upload_mb`), stream-parse, and use the existing windowed LLM path (`chunked=true`) |
| Regional languages beyond Hinglish (Marathi, Tamil) and homoglyph obfuscation (Cyrillic letters) | No such text in the data | Add a language-ID step, per-language lexicons and prompts, and Unicode confusable folding (NFKC plus a homoglyph map) in Layer 1 |
| Sarcasm and tone that only audio reveals | Text only | Add audio features (pitch, volume) or human review for calls flagged as tense; do not infer abuse from text alone |
| Impersonation (a third party who knows the DOB) | No customer database or voice data | Require two factors or an OTP to the registered mobile for disclosures; add voice biometrics where permitted |
| Disclosures over SMS or WhatsApp outside the call | Calls only | Apply the same tagger and decision rules to outbound message logs, with message time joined to the call timeline |
| RBI calling-hours and call-frequency rules | No call timestamps or per-customer call history | Join call metadata (start time, customer ID, attempt count) and add rule checks next to the compliance verdict |
| Customer distress or self-harm statements | Not profanity; no such lines in the data | A separate detector and escalation path to a trained human, independent of the profanity result |
| Silent behaviour changes after LLM model updates | Single model version during the assignment | Pin model versions, and run the fixture suite and a labelled regression set as a gate on every model or prompt change |
| Time-to-detection for real-time alerting during live calls | Batch transcripts only | Run Layers 1–3 incrementally per utterance (the state machine is already sequential); alert on the first violation; keep the LLM out of the real-time path |
| Human-review queue for abstained or low-confidence calls | No reviewers in the assignment | Enable `abstain_band`, queue those calls with evidence and state trace, and feed reviewer corrections back as training data |

Source: assignment brief, section 11 of the build plan; production handling is a design proposal, not measured.

## 9. Assumptions

All assumptions and dataset-specific decisions, with the effect if each is wrong, are listed in `docs/assumptions.md`. The ones with the largest effect on the results are:

1. City-only address verification is accepted for this dataset (`accept_address_city: true`).
2. A generic loan-type mention is not a disclosure (`strict_generic_mention: false`).
3. Read-out confirmation is not verification; read-out calls in the provided data are marked `uncertain`.
4. There is no customer database: an answer is assumed correct if the agent proceeds without rejecting it.
5. `SENSITIVE` is Agent-only.
6. Labels propagate within a template.

## 10. Limitations

The main limitation is the data: the provided calls are synthetic, templated and English-only, so they are easier than real calls and cannot separate the methods on their own.

1. **Synthetic, templated data.** 100 calls from 16 templates, with the naive keyword verdict constant within every template (`reports/eda.md`). Scores on the provided data are optimistic for any method.
2. **Small sample.** The effective sample size is 16 templates; CV standard deviations will be large, and the HARD set has 35 calls.
3. **HARD set drafted by an LLM.** Its transcripts and draft labels were written by Claude and then reviewed. It may share blind spots with the LLM systems and does not reproduce real ASR noise.
4. **Free-tier LLM limits.** The Groq free tier allows 100 requests per day and 8K tokens per minute per model (rate-limit response headers, 2026-12-14). LLM runs skipped because of these limits are listed with the results. At the configured prices, a paid-tier full run is estimated at about USD 0.13 (prices relayed by the reviewer, pending confirmation).
5. **Uncalibrated LLM confidences.** LLM confidences are self-reported and are not comparable with the calibrated ML probabilities.
6. **No customer database.** The system cannot tell whether a verification answer is correct; it relies on the agent not rejecting it.
7. **No audio.** Tone, sarcasm and diarization quality cannot be assessed.
8. **Hinglish, Devanagari and obfuscation** are tested only on fixtures and the HARD set; the provided data contains none.

## 11. Future improvements

The next steps target the data limitation first, then production hardening.

1. Evaluate on real, anonymised call transcripts with ASR noise, and label them with the same guidelines.
2. Require a stronger verification factor in production (full address, two factors, or an OTP) and re-run with `accept_address_city: false` and `strict_generic_mention: true`.
3. Calibrate LLM confidences on a labelled set (for example, Platt scaling on the self-reported score) so the cascade can mix sources on one scale.
4. Enable the abstain band and a human-review queue; feed corrections back into B-ML training.
5. Add multilingual sentence embeddings (`paraphrase-multilingual-MiniLM-L12-v2`) as an offline B-ML feature experiment, outside the deployed app.
6. Extend lexicons and prompts to Marathi, Tamil and homoglyph obfuscation, with a language-ID step.
7. Run Layers 1–3 incrementally per utterance for real-time alerting.
8. Use the fixture suite and a labelled regression set as a release gate for every model or prompt change.
