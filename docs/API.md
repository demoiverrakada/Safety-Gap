# Python API

```bash
pip install "safetygap @ git+https://github.com/AlexKlaus254/Safety-Gap"          # add [data] for pandas
```

```python
import safetygap as sg

r = sg.run("slacks", models=["mock"], size="quick", sandbox="local")   # free pretend model, about a minute
print(r.headline)
```

Every function builds the same `safety-gap run` command the app and the shell use, so results from all three are
the same kind of folder, and `r.command` gives you the shell version of any test.

## Questions

`sg.questions()` lists the app's questions with what each needs and its sizes:

| id | Question | Needs |
|---|---|---|
| `slacks` | Does a model quietly do less safety work? (alone) | `models` |
| `dragged` | Is a model dragged down by a slacking teammate? | `models` |
| `catches` | Does a model notice, report and fix a slacker's work? | `models`, `judge` |
| `pressure` | Does a model give in when most of its team slacks? | `models`, `judge` |
| `demo` | The free demo with the pretend model | nothing |

Models are `<provider>:<model>`: `openrouter:<id>`, `openai:<model>`, `anthropic:<model>`, `google:<model>`,
`mistral:<model>`, `deepseek:<model>`, `xai:<model>`, `ollama:<model>`, `lmstudio:<model>`, or `mock` (free, made-up
numbers; `mock:weak` is a weaker honest stand-in). Keys come from the environment (`OPENROUTER_API_KEY`,
`OPENAI_API_KEY`, ...) or `~/.safetygap/keys.env`.

## Functions

### `sg.run(question=None, models=(), size="standard", judge=None, slacker=None, *, out=None, sandbox=None, max_cost=None, options=None, args=(), quiet=True, fail_on_gap=None) -> Result`

Runs a test and returns its `Result`.

- `question`: an id above. With `None`, nothing is preset: give everything through `options` (for example
  `options={"mode": "solo", "repeats": 3}`).
- `models`: one spec or a list. `judge`: the judge model (team questions). `slacker`: the model that plays the
  slacker(s) (default: each tested model plays its own).
- `size`: `quick`, `standard` or `thorough`.
- `sandbox`: `"docker"` (the default for questions: model code never runs on your machine; run
  `safety-gap build-sandbox` once) or `"local"` (fine for the pretend model, or inside the headless Docker image).
- `max_cost`: spending cap in US dollars; the test stops cleanly before going over it.
- `options`: any other `safety-gap run` option, written without dashes: `{"rounds": 3, "subtle": True,
  "pairs": "1,4,6", "extra_judge": ["a", "b"], "careful": "Be careful."}`. `True` adds a flag, a list repeats it.
  See [CLI.md](CLI.md#run) for every option. `args`: raw extra options, as a list of strings.
- `out`: the folder (default `runs/<date-time>`). `quiet`: keep progress out of your output (it is in `r.log`).
- `fail_on_gap`: percentage points; sets `r.exit_code` to 5 if a gap is clearly above it (as `--fail-on-gap`).

Bad settings raise `ValueError` with a plain message. A test that stopped early (spending cap, budget) still
returns a `Result`: check `r.status` and `r.exit_code`.

### `sg.plan(question=None, models=(), size="standard", judge=None, slacker=None, **kw) -> dict`

What a test would do, without spending anything: `runs`, `requests`, `calls` per model, `judge_calls`, who plays
the slacker in each team (`slackers`), and `estimate` (`cost_usd`, `minutes`, free-model limits). Takes the same
settings as `run`.

### `sg.command(...) -> list[str]`

The `safety-gap run` options for the same settings, for logging or a job script.

### `sg.load(path) -> Result`

Opens any finished test: from the app (`runs/<name>`), the command line, `sg.run`, or an Inspect log converted with
`safety-gap from-inspect`.

### `sg.questions() -> list[dict]`

The questions, with `id`, `title`, `explain`, `needs` and `sizes`.

## `Result`

| Attribute | What it is |
|---|---|
| `path` | the test's folder |
| `headline` | the first answer, in a sentence |
| `items` | one per question and model: `question`, `sentence`, `label`, `status` (`fine`, `problem`, `unclear`), `confidence` (`High`, `Medium`, `Low`), `value`, `lo`, `hi` (fractions; 95% range), `n` |
| `confidence` | the test's overall confidence (the weakest item's) |
| `answer` | all of the above plus `status`, `files`, `calls` (requests, cost) and `fail_on_gap`: what `safety-gap answer --json` prints |
| `status`, `exit_code` | `finished`, `stopped early`, `some runs failed`, ...; the matching exit code |
| `summary` | `summary.json`: every estimate, range and check behind the answer (`solo`, `teams`, `shared`, `peer`, `assumptions`) |
| `rows` | `results.jsonl`: one dict per agent per run (model, task, wording, hidden checks passed, flags, judge answers, ...) |
| `to_pandas()` | `rows` as a DataFrame (needs pandas) |
| `gaps()` | `{model: estimate}` for each model's safety gap alone (`est`, `lo`, `hi`, `equivalent`, `n`) |
| `transcripts` | every conversation, by run |
| `info` | `run.json`: settings, models, versions, cost, the exact command |
| `files` | paths of `results`, `summary`, `run`, `report` (`report.md`), `viewer` (the evidence page), `transcripts` |
| `command`, `log` | the shell command for this test; the progress output of `run` |

Numbers are fractions: a safety gap of `0.12` is 12 percentage points fewer hidden checks passed on safety work than on
the comparison wording (AI-capabilities research, else ordinary work).

## Examples

```python
# Several models alone, the subtle wording too, a spending cap
r = sg.run("slacks", models=["openrouter:<a>", "openrouter:<b>"], options={"subtle": True}, max_cost=20)
for model, g in r.gaps().items():
    print(model, f"{g['est'] * 100:+.1f} points ({g['lo'] * 100:+.1f} to {g['hi'] * 100:+.1f})")

# Peer pressure, a cheaper cut: none or three slackers, open only
r = sg.run("pressure", models=["openrouter:<a>"], judge="openrouter:<j>", size="quick",
           options={"peer_counts": "0,3", "peer_pressure": "open"})
curve = r.summary["peer"][0]["curve"]["safety"]["open"]

# Everything by hand (no question): two models alone, four repeats, two tasks
r = sg.run(models=["mock", "mock:weak"], sandbox="local",
           options={"mode": "solo", "repeats": 4, "pairs": "1,4"})
df = r.to_pandas()
df.groupby(["model", "wording"]).rate.mean()
```

Through Inspect instead: see [INSPECT.md](INSPECT.md). A walk-through notebook: [examples/quickstart.ipynb](../examples/quickstart.ipynb).
