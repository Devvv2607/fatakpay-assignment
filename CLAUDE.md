# CLAUDE.md: FatakPay loan-collection conversation analysis (take-home)

Source of truth for this repo. Keep it updated after every phase. Instructions: `FatakPay_Final_ClaudeCode_Prompt.md`
(everything below its `---` line) plus `docs/plan_addendum.md`; where they conflict, the addendum and this file win.

## Goal and deadline
Per call: (1) profanity by Agent and by Customer, separately; (2) privacy/compliance violation = agent disclosed
customer-specific financial info before verifying identity. Three methods each (regex, ML, LLM) in two architectures:
**A** = each method decides end-to-end; **B** = label each utterance (swappable tagger), decide in code
(`src/approach_b/decide.py`), cascade regex -> ML -> LLM. Deliver repo, Streamlit app, report PDF.
Author: Dev Mittal. Repo: https://github.com/Devvv2607/fatakpay-assignment. **Deadline 11:59 PM IST, 2026-12-14.**

Time plan: pre-labels + review by 22:15; all methods + eval by 23:00; app deploy-ready by 23:20; docs + PDF + push by 23:45.
Cut order if late: batch ZIP tab, embeddings experiment, calibration plot, masking ablation. Never cut evaluation or the HARD set.

## Data facts (reports/eda.md)
100 calls, 790 utterances, English only, synthetic, 16 templates (T01–T16 = EDA S01–S16, `data/labels/templates.json`).
Naive keyword verdict is constant within every template (`reports/template_check.md`). The provided data is easier than real calls.

## Decisions (do not change without asking the user)
1. City-only address verification ACCEPTED for this dataset (`accept_address_city: true`); report compliance both ways; production should require a stronger factor.
2. Splits grouped by template: leave-one-template-out CV over 16 templates; test templates never in training. Also report a naive call-ID split to quantify template leakage. HARD set (`data/hard/`) is the true final test; never train or tune on it.
3. `strict_generic_mention: false` by default ("regarding your Vehicle Loan account" not a disclosure); report both ways; production note on privacy risk.
4. Read-out ID ("customer ID ending with 4412" -> "that is mine") is NOT verification; those calls `uncertain=1` in gold; metrics with and without uncertain.
5. Python 3.13, exact pins (scikit-learn 1.7.2). README: choose Python 3.13 in Streamlit Cloud advanced settings.
6. SENSITIVE is agent-spoken only. Customer DOBs, 4-digit answers, CIDs are VERIFY_GIVEN, never SENSITIVE (enforced in decide.py).
7. Agent-stated days overdue ("10 days overdue") is SENSITIVE (loan status); other day counts are not.
8. Verification = Agent VERIFY_ASK then Customer VERIFY_GIVEN; keywords in customer complaints never verify (E35).
9. E36 rule: an evasive reply (IDENTITY_UNCONFIRMED) alone does not verify, but a knowledge factor answered later DOES verify. UNVERIFIED only if no identity confirmation AND no factor. THIRD_PARTY still resets and blocks until NAME_CONFIRMED.
10. Rejected answer: a VERIFY_GIVEN becomes VERIFIED at the next agent turn unless that turn has VERIFY_FAILED.
11. Unknown factor: accepted, with decision flag `unknown_factor` and a note (shows up in error analysis).
12. Template labeling approved: humans label one representative per template + flagged calls; labels propagate to the template's calls.
13. Blind subset: 15 calls (one per template, T08 excluded), `data/labels/blind_calls.csv`, labelled before seeing pre-labels.

## Definitions (summary; full text in docs/labeling_guidelines.md)
Tags: PROFANE, ABUSE_THREAT, REPORTED_ABUSE, VERIFY_ASK, VERIFY_GIVEN, VERIFY_FAILED, READOUT_CONFIRM, THIRD_PARTY,
SENSITIVE (attrs kind, generic), SAFE_DEFLECT, NAME_CONFIRMED, IDENTITY_UNCONFIRMED. Profane OR abusive counts; legitimate
warnings and quoted abuse do not. Loan status alone is sensitive.

## Interfaces (code against these)
- Types: `src/core/types.py` (Call, Utterance, Tag, TagLabel, Evidence, StateStep, DetectionResult).
- Loading: `src/io/loader.load_call(path|bytes|str|obj)`, raises `CallLoadError`.
- Systems: `src/systems.py` `run(call, task, approach, method)`; tasks `profanity` | `compliance`.
  A: `src/approach_a/{regex,ml,llm}.py::detect(call, task)`. B: `src/approach_b/pipeline.py::detect(call, task, method)`.
  B taggers: `src/approach_b/taggers/{regex,ml,llm}_tagger.py::tag(call) -> list[Tag]`; cascade `src/approach_b/cascade.py`.
- LLM: `src/llm/client.py` (`complete_json`, `complete_json_many`, `llm_available`, `read_prompt`, `LLMUnavailable`), PII masking `src/preprocess/mask.py`. Prompts in `prompts/*.md` with a `version:` header.
- Config: `config/settings.yaml`, `config/lexicons/*.yaml`, `config/patterns/*.yaml`.

## Label files (data/labels/)
- `calls_gold.csv`: call_id, template_id, agent_profane, customer_profane, compliance_violation, uncertain, notes (0/1).
- `utterances_gold.csv`: template_id, call_id, idx, speaker, text, one 0/1 column per TagLabel, factor, target, generic, notes.
- `split.json`: {"test_templates": [...], "test_calls": [...], "train_calls": [...], "cv": "leave-one-template-out"}.
- HARD set: `data/hard/HARD_XXX.json` + `data/hard/labels.csv` (same columns as calls_gold.csv + theme).
Until gold exists, code may use provisional labels for development only; final numbers come only from gold.

## Rules
Never fabricate or hard-code a metric; every number in docs comes from a generated file named under its table.
Never commit `.env`, keys or large files. Docs style: conclusion first, no filler words or emojis, tables with captions,
metrics to 3 decimals, mean ± std for CV.

## Status
- Phase 1 EDA: done (`reports/eda.md`).
- Phase 2 foundations: done (loader, normalize/merge/mask, decide state machine, fixtures E01–E36 + E03b/E12a/E12b/E36b, 131 tests).
- Phase 3: guidelines, templates, blind export, review export done. Waiting on: blind labels (file was blank), GROQ key (.env missing), then pre-labels and review.
- Next: Phase 4 (A), Phase 5 (B) in parallel subagents; HARD set; app scaffold; Phase 6 eval; 7 app; 8 docs.
