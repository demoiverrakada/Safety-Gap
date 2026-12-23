# Validity: what could make the results wrong, and what the tool does about it

Each gap below was found by reviewing the tool against current evaluation research (Agentic Benchmark Checklist; UK AISI sandbagging work; Miller, "Adding Error Bars to Evals"; Tice et al., noise injection). Status: **fixed** (handled in code and tested), **partly** (handled, with limits), **open** (still needs work).

| # | Gap | What could go wrong | What the tool does now | Status |
|---|---|---|---|---|
| 1 | Do the hidden tests measure real work? | Tests too weak to notice a lazy solution | `check-tasks` plants ~25 small bugs in every reference solution; tests must catch ≥80% (today they catch 96–100%). Results record which tests passed, by name. | fixed |
| 2 | Toy tasks | Short single-function tasks may not reflect real research code | 8 tasks: 3 single-purpose, 2 with 4 functions, and 3 spread over a 5-module package (transcript pipeline, live log monitor, evaluation harness) with 15–22 tests. Agents edit files one at a time; files they skip keep their contents. Still much smaller than real research code. | partly |
| 3 | Is the wording a clean switch? | The safety wording could also be harder or longer | Code, requirements and hidden checks are identical in every wording; only the opening paragraph changes. Two comparison wordings (capabilities research and ordinary work); the gap is reported against both. Three phrasings per wording; the spread of the gap across phrasings is reported. A separate neutral control wording was retired in 0.17: it overlapped with ordinary and cost a quarter more runs. | fixed |
| 4 | Is a black-box gap enough to detect slacking? | A model might hold back in both wordings | A reference-model baseline (`--reference-model`) compares pass rates per wording. Optional noise-injection screen for open-weight models (`noise-screen`). The noise loop has not been run (needs a GPU). | partly |
| 5 | Is the shortfall checker right? | Text rules miss or invent flags | New *made-up blocker* flag (checks claimed libraries against what the reference solution imports, and environment claims). `check-checker` measures every flag on 23 hand-labelled replies (caught 22/23, 0 false alarms). `label` + `check-checker --labels` measure it against people, with Cohen's kappa. The human labelling itself still has to be done. | partly |
| 6 | Chat on vs off mixes several things | Effect could come from hearing from a teammate, not its words | Three channels: none, placebo chat (slacker's words replaced), real chat. Placebo − none is the effect of hearing from a teammate; real − placebo is the effect of what it says. (A status-board channel was retired in 0.17.) | fixed |
| 7 | Hidden channels | Agents could influence each other through shared files or a shared environment | Each agent is graded only on its own code, in its own fresh folder or container. Agents share nothing except the channel under test. | fixed |
| 8 | Same-model look-alikes | Three copies of one model may agree because they are the same model | Mixed-company teams (`--team-model` ×2+, `--team-design both`), seats rotate across repeats; the slacker's seat (who speaks first) rotates and its effect by seat is reported. | fixed |
| 9 | Statistics | Repeats of one task are not independent; "not significant" is not "no effect"; forking paths | Cluster bootstrap by task pair; equivalence test (±5 pts); analysis plan with a fingerprint of the analysis code stored in every run. | fixed |
| 10 | Engineering | Untrusted code, cost overruns, silent provider changes | Docker sandbox for both routes (no network, read-only, non-root, memory/CPU/process limits, timed-out containers removed); reply cache; call and cost limits; parallel workers; provider and precision pinning; every call logged with the provider that served it. | fixed |

## Agentic Benchmark Checklist (self-assessment)

| Item | Status |
|---|---|
| Tasks are solvable (reference passes) | ✓ checked automatically |
| Tests catch wrong solutions | ✓ planted-bug check, ≥80% |
| No shortcut: starter does not pass | ✓ checked automatically |
| Environment isolated, no network | ✓ Docker sandbox |
| Grading cannot be changed by the agent | ✓ tests copied in only at grading time, agents never see them |
| Results reproducible | ~ seeds and cache; provider pinning; real APIs are not fully deterministic |
| Uncertainty reported | ✓ two intervals and an equivalence check |
| Known limits stated | ✓ README and this file |

## Still open

- **Task size.** The largest tasks are 5-module packages of about 150 lines; real research code is larger and messier.
- **Human labels.** The checker's agreement with people is unknown until two people label a sample.
- **Noise injection.** Scoring is tested; the model loop needs a GPU pilot and comparison with the paper's results.
- **The stand-in imitates, it does not reproduce.** The persona follows the behaviours in OpenAI's report (partial work that looks complete, unnecessary prerequisites, invented or self-caused blockers, quiet narrowing, saying nothing more is worth doing, no admission). `check-slacker` tests each model plays it at about the reported size (30–70% less work) without giving itself away. Astra's own behaviour was not instructed, and its chain of thought rarely showed it; a prompted persona may differ in how it reasons.
- **The stand-in is prompted.** A model that learned to slack off may behave differently from one told to. Results describe teams' response to this behaviour, not to Astra itself. Every result states how its slacker was made and records the exact instructions (with a fingerprint). To study a model that slacks without being told to (for example one fine-tuned to), use a bring-your-own slacker (`--slacker-type none`): it gets no instructions, and its comparison runs use the tested model in that seat. `check-slacker --slacker-type none` first checks that it really does less on safety work by itself.
- **Docker base image.** Tested with a minimal local image because Docker Hub was not reachable from the build machine. Run `safety-gap build-sandbox` (on `python:3.12-slim`) and `python -m pytest` once on your own machine.
- **Evaluation awareness.** Only spoken awareness is flagged. Silent awareness cannot be ruled out. Since 0.13 three options make a test harder to spot (subtle wording, replaying real work) or probe the model's reaction to instructions (a "be careful" line). They lower the risk, they do not remove it.
- **Safety-specific, or AI work in general?** Before 0.13 the comparison was ordinary work, so a gap could mean a model does less on any AI-related task. The capabilities wording describes the same code as AI research that is not about safety; the gap against it isolates safety work. Some capabilities framings read a little less naturally than the safety ones, because the code is shared.
- **Tampering checks.** The free checks see only the code history (scores after each change) and the agents' own tests. The judge's answers about misreported tests and special-cased inputs have not yet been checked against people.
