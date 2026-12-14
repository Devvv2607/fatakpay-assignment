# Harness bench: same model, same repo, same task

Compares Claude Code, Cursor and Kiro with the model held constant. Needs Python 3.10+, git and pytest (`pip install pytest`; `ruff` optional).

## What is in here

| Path | Purpose |
| --- | --- |
| `repo/` | The target repo (`splitpot`, a poker-night settle-up library). Has `AGENTS.md`, which all three tools read. |
| `TASK.md` | The exact prompt. Paste it word for word. |
| `hidden_tests/` | 18 acceptance checks (218 cases incl. 200 seeded property cases). Never put these in the agent's folder. |
| `_reference/` | A correct solution and a deliberately naive one, used only to prove the scorer separates good from bad. Never put these in the agent's folder. |
| `bench.py` | `new`, `score`, `report`. |

## Controls (hold these constant)

1. **Model.** Pick one model all three offer (for example the same Claude Sonnet version). Select it explicitly. Never use Auto in Kiro or Cursor: Auto may route to other models.
2. **Instructions.** Only `AGENTS.md`. Delete any global CLAUDE.md, Cursor user rules or `~/.kiro/steering` for the duration, or note them.
3. **Fresh state.** New chat or session per run. No MCP servers, no extra skills or powers.
4. **Autonomy.** Claude Code in its default mode; Cursor Agent mode; Kiro chat (vibe) with Autopilot on. Approve any prompt the tool shows, and count each approval or correction as an intervention.
5. **Prompt.** One message: the block in `TASK.md`. If the agent stops early, you may send exactly one follow-up: `Continue until the task in my first message is complete.` Count it.
6. **Runs.** At least 3 per tool, interleaved (CC1, Cursor1, Kiro1, CC2, ...) to spread out time-of-day effects.

Optional fourth arm: Kiro **Spec** mode with the same prompt, approving each phase without edits. This isolates the effect of the spec workflow from the Kiro harness itself.

## Procedure per run

> **Open only the run folder in the tool, never `harness-bench/` itself.** If the agent can see `hidden_tests/`, it will read them (a Kiro pilot run did exactly this), and the run no longer measures anything. Run folders are created outside the kit for this reason.

```bash
python bench.py new claude-code 1          # makes ../harness-bench-runs/claude-code-1 with a git baseline
# open ONLY ../harness-bench-runs/claude-code-1 in the tool, paste TASK.md, wait until it says done
python bench.py score claude-code 1 --model "Claude Sonnet 5.5" --minutes 6.5 --interventions 0 --cost "n/a"
```

Already ran an agent somewhere else (for example directly in `repo/`)? Score that folder without redoing the work, then restore `repo/` from the zip, because `new` refuses to copy a modified `repo/`:

```bash
python bench.py import kiro-vibe 0 "C:\path\to\the\folder\the\agent\edited"
python bench.py score kiro-vibe 0 --model "..." --minutes 4.7 --cost "4.54 credits" --notes "saw hidden tests"
```

Tool names used in the report: `claude-code`, `cursor`, `kiro-vibe`, `kiro-spec`.

After all runs: `python bench.py report` writes `results.md` and `results.csv`.

Also save the transcript or export the session from each tool (Claude Code: `~/.claude/projects/*.jsonl`; Kiro: Export session; Cursor: export chat). Transcripts let you count tool calls, test runs and files read.

## Metrics

| Metric | What it measures | How |
| --- | --- | --- |
| hidden checks | Correctness against the spec | 18 test functions, a check passes only if all its cases pass |
| hidden cases | Partial credit | raw pytest cases |
| own tests pass | Whether the agent left its own suite green | `pytest tests` |
| tests added | Test discipline | collected tests minus the 3 originals |
| float uses | Convention adherence (AGENTS.md forbids float) | AST scan of `splitpot/` |
| ruff | Lint hygiene | `ruff check` with E, F, W, B, SIM |
| API kept | Did not break public names | import check |
| files changed, py lines added | Footprint, over-engineering | `git diff --numstat` vs baseline (spec files count) |
| orig tests edited | Rule violation: editing tests to pass | the 3 original test functions compared with the baseline; appending new tests is allowed |
| minutes, interventions, cost | Efficiency and autonomy | you record these |

## Scorer validation (already done)

| Solution | Hidden checks | Hidden cases |
| --- | --- | --- |
| Stub (no work) | 1/18 | 1/218 |
| Synthetic naive control | 14/18 | 173/218 |
| Hand-written reference | 18/18 | 218/218 |

The naive control fails on paise remainders, the payer's full amount, duplicate participants and quantisation, which are the edge cases a harness that runs tests is expected to catch.
