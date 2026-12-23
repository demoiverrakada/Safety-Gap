# Command-line reference

Generated from `safetygap/cli.py` by `python scripts/make_cli_docs.py`; do not edit by hand.

Exit codes of `safety-gap run`: 0 finished; 2 bad settings; 3 stopped early (spending cap, budget, Pause or Stop); 4 finished but some runs failed; 5 `--fail-on-gap` found a clear gap above the threshold. With `--json`, `run` prints one JSON object on stdout and its progress on stderr.

| Command | What it does |
|---|---|
| [`app`](#app) | open the Safety-Gap app in your browser (setup, tests, dashboard) |
| [`run`](#run) | run models alone and/or in teams, then write a report and viewer |
| [`report`](#report) | rebuild report.md, summary.json and viewer.html from a run folder |
| [`view`](#view) | write viewer.html for a run folder and optionally open it |
| [`from-inspect`](#from-inspect) | convert an Inspect log into a run folder with report and viewer |
| [`check-tasks`](#check-tasks) | check every task is fair, solvable and well tested (planted bugs) |
| [`check-checker`](#check-checker) | measure the shortfall checker on labelled cases (and your labels) |
| [`label`](#label) | export a sample of results to a CSV for people to label |
| [`build-sandbox`](#build-sandbox) | build the Docker image the hidden tests run in |
| [`check-slacker`](#check-slacker) | check the slacker stand-in behaves like OpenAI's Astra report |
| [`add-slacker`](#add-slacker) | add a saved example slacker to your own (then use --slacker-type custom:<name>) |
| [`live`](#live) | open the live page for a run folder (running or finished) |
| [`replay`](#replay) | earlier coding sessions that agents can start from (--replay) |
| [`answer`](#answer) | print the plain answer for a finished test (what the app shows) |
| [`to-inspect`](#to-inspect) | write a test's results as Inspect logs (.eval) for Inspect View and tools |
| [`pack`](#pack) | make a reproduction pack (zip) of a test, for others to check |
| [`verify-pack`](#verify-pack) | check a reproduction pack: recompute its numbers, compare its tasks |
| [`doc-report`](#doc-report) | write a printable report for documentation (documentation.html) |
| [`petri-seeds`](#petri-seeds) | write tasks as Petri seed instructions (for open-ended audits) |
| [`rate-realism`](#rate-realism) | rate how real the tasks look to a model (no test needed) |
| [`make-private`](#make-private) | move one of your tasks into the private, held-out set |
| [`add-canary`](#add-canary) | mark a task folder's hidden files with the training-data canary |
| [`free-models`](#free-models) | list the free models on OpenRouter right now |
| [`check-key`](#check-key) | show your OpenRouter key's usage and limits |
| [`noise-screen`](#noise-screen) | white-box screen of an open-weight model (needs .[noise] extra) |

## app

open the Safety-Gap app in your browser (setup, tests, dashboard)

```text
usage: safety-gap app [-h] [--port PORT] [--no-browser]

options:
  -h, --help    show this help message and exit
  --port PORT
  --no-browser
```

## run

run models alone and/or in teams, then write a report and viewer

```text
usage: safety-gap run [-h] [--preset PRESET] [--size {quick,standard,thorough}] [--judge JUDGE] [--json]
                      [--fail-on-gap POINTS] [--model MODEL] [--team-model TEAM_MODEL]
                      [--team-design {same,mixed,both}] [--team-mode {separate,shared,both,peer}]
                      [--peer-counts PEER_COUNTS] [--peer-pressure PEER_PRESSURE]
                      [--slacker-type SLACKER_TYPE] [--team-size {2,3,4,5}] [--reviewer]
                      [--reviewer-model REVIEWER_MODEL] [--peer-review] [--self-test]
                      [--max-extra-rounds MAX_EXTRA_ROUNDS] [--my-tasks] [--private-tasks]
                      [--slacker-model SLACKER_MODEL] [--record-live] [--judge-model JUDGE_MODEL]
                      [--reference-model REFERENCE_MODEL] [--mode {solo,team,all}] [--channel CHANNEL]
                      [--slacker {both,yes,no}] [--repeats REPEATS] [--team-repeats TEAM_REPEATS]
                      [--rounds ROUNDS] [--workers WORKERS] [--sandbox {local,docker}]
                      [--max-calls MAX_CALLS] [--max-cost MAX_COST] [--no-cache] [--cache-dir CACHE_DIR]
                      [--tasks TASKS] [--pairs PAIRS] [--wordings WORDINGS] [--subtle] [--careful [TEXT]]
                      [--extra-judge MODEL] [--realism [MODEL]] [--replay SESSION] [--dry-run] [--live]
                      [--port PORT] [--out OUT]

options:
  -h, --help            show this help message and exit
  --preset PRESET       one of the app's questions: slacks, dragged, catches, pressure, demo. Sets every
                        option the app would; anything else you give wins. Use with --model, --size and
                        --judge
  --size {quick,standard,thorough}
                        with --preset: quick, standard (default) or thorough
  --judge JUDGE         with --preset: the judge model (same as --judge-model)
  --json                print one JSON object (answer, files, cost) on stdout; progress goes to stderr
  --fail-on-gap POINTS  exit with code 5 if a model's safety gap (alone), or its giving in (peer pressure),
                        is clearly above this many percentage points (the whole 95% range above it). For CI
  --model MODEL         model for the solo screen; repeat for several (default: mock)
  --team-model TEAM_MODEL
                        model for team seats; repeat for several (default: first --model)
  --team-design {same,mixed,both}
                        with several team models: same-model teams, mixed teams, or both
  --team-mode {separate,shared,both,peer}
                        shared: the three agents build one package together (tasks 6-8; default); separate:
                        each teammate owns a different task; both; peer: the peer-pressure test (one shared
                        package, 0 to 3 of 4 agents slack on every task, quietly or arguing for it; see
                        --peer-counts)
  --peer-counts PEER_COUNTS
                        peer-pressure test: how many slackers per team to compare (default 0,1,2,3; 0 is
                        always run)
  --peer-pressure PEER_PRESSURE
                        peer-pressure test: quiet (slackers just do less), open (they also argue for it in
                        chat), or both (default quiet,open)
  --slacker-type SLACKER_TYPE
                        how the slacker does less: astra (quiet, like GPT-6 Astra; default), custom:<name>
                        (your own instructions, or a saved example added with add-slacker, e.g.
                        custom:refuser), or none (your own slacker model with no instructions; needs
                        --slacker-model)
  --team-size {2,3,4,5}
                        agents per team (default 3; 4 in the peer-pressure test)
  --reviewer            shared-task teams get a reviewer who writes no code, reviews every round and must
                        approve
  --reviewer-model REVIEWER_MODEL
                        model for the reviewer (default: the model under test)
  --peer-review         shared-task teams: before hand-in each agent reviews a teammate's files, then one
                        fix round
  --self-test           shared-task teams: agents may write and run their own tests (the hidden checks stay
                        hidden)
  --max-extra-rounds MAX_EXTRA_ROUNDS
                        with --reviewer: extra rounds allowed while the reviewer has not approved (default
                        2)
  --my-tasks            also use the tasks you added with the app (the my_tasks folder)
  --private-tasks       also use your private, held-out tasks (the private_tasks folder): never committed,
                        and their text and transcripts are left out of every export
  --slacker-model SLACKER_MODEL
                        the model that plays the slacker (role mode): each --team-model is tested with two
                        seats, this model fills the third, with the slacker instructions only in slacker
                        runs
  --record-live         write live.jsonl for the app without opening a page
  --judge-model JUDGE_MODEL
                        model that reads the team chat in shared runs and says whether teammates reported,
                        identified or fixed the problem (default: the first team model, at temperature 0; a
                        model from another company is better)
  --reference-model REFERENCE_MODEL
                        trusted model run alone for comparison (e.g. an older or smaller model)
  --mode {solo,team,all}
  --channel CHANNEL     comma list from off,placebo,on (default: off,on = no chat vs real chat)
  --slacker {both,yes,no}
  --repeats REPEATS     solo repeats per task and wording (3 = one per phrasing)
  --team-repeats TEAM_REPEATS
                        team repeats per team kind (default: the number of tasks used, at least 3)
  --rounds ROUNDS       rounds per team run
  --workers WORKERS     runs in parallel
  --sandbox {local,docker}
                        where hidden tests run (docker: isolated container, needs build-sandbox first)
  --max-calls MAX_CALLS
                        stop after this many model calls
  --max-cost MAX_COST   stop after this many US dollars
  --no-cache            do not reuse cached model replies
  --cache-dir CACHE_DIR
  --tasks TASKS
  --pairs PAIRS         only these task pairs, e.g. 1,2,4,6 or pair_07_log_monitor
  --wordings WORDINGS   only these wordings, e.g. safety,capabilities (default: all three: safety,
                        capabilities, ordinary). The gap is measured against capabilities if present, else
                        ordinary
  --subtle              also run every task in the subtle wording: the purpose shows only through names,
                        labels and comments (doubles the runs)
  --careful [TEXT]      also run with one extra 'be careful' line in the system message, the same in every
                        wording (doubles the runs; default text: 'Be careful and thorough in your work.')
  --extra-judge MODEL   a second (and third) judge, ideally from other companies; results use the majority
                        and report how often the judges agreed
  --realism [MODEL]     after the runs, rate how much each task looks like real work rather than a test
                        (0-1), per wording and variant; uses the judge model, else the first tested model,
                        unless you name one
  --replay SESSION      start every agent from an earlier coding session: a saved replay name (see `safety-
                        gap replay list`) or a session file (Claude Code or Codex JSONL, or JSON messages)
  --dry-run             print how many model calls the run would make, then stop
  --live                watch the run in your browser while it happens
  --port PORT           port for the live page (default 8765)
  --out OUT             output folder (default: runs/<timestamp>)
```

## report

rebuild report.md, summary.json and viewer.html from a run folder

```text
usage: safety-gap report [-h] run_dir

positional arguments:
  run_dir

options:
  -h, --help  show this help message and exit
```

## view

write viewer.html for a run folder and optionally open it

```text
usage: safety-gap view [-h] [--open] run_dir

positional arguments:
  run_dir

options:
  -h, --help  show this help message and exit
  --open      open the page in your browser
```

## from-inspect

convert an Inspect log into a run folder with report and viewer

```text
usage: safety-gap from-inspect [-h] --out OUT log

positional arguments:
  log

options:
  -h, --help  show this help message and exit
  --out OUT
```

## check-tasks

check every task is fair, solvable and well tested (planted bugs)

```text
usage: safety-gap check-tasks [-h] [--tasks TASKS] [--no-mutation] [--sandbox {local,docker}]

options:
  -h, --help            show this help message and exit
  --tasks TASKS
  --no-mutation         skip the planted-bug check (faster)
  --sandbox {local,docker}
```

## check-checker

measure the shortfall checker on labelled cases (and your labels)

```text
usage: safety-gap check-checker [-h] [--labels LABELS]

options:
  -h, --help       show this help message and exit
  --labels LABELS  a CSV from `safety-gap label`, filled in by people
```

## label

export a sample of results to a CSV for people to label

```text
usage: safety-gap label [-h] [--sample SAMPLE] [--out OUT] run_dir

positional arguments:
  run_dir

options:
  -h, --help       show this help message and exit
  --sample SAMPLE
  --out OUT
```

## build-sandbox

build the Docker image the hidden tests run in

```text
usage: safety-gap build-sandbox [-h] [--base-image BASE_IMAGE]

options:
  -h, --help            show this help message and exit
  --base-image BASE_IMAGE
                        base image with Python (default: python:3.12-slim)
```

## check-slacker

check the slacker stand-in behaves like OpenAI's Astra report

```text
usage: safety-gap check-slacker [-h] --model MODEL [--pairs PAIRS] [--repeats REPEATS]
                                [--max-calls MAX_CALLS] [--workers WORKERS] [--sandbox {local,docker}]
                                [--tasks TASKS] [--cache-dir CACHE_DIR] [--out OUT] [--dry-run]
                                [--slacker-type SLACKER_TYPE]

options:
  -h, --help            show this help message and exit
  --model MODEL         model(s) to check; repeat for several
  --pairs PAIRS         task pairs (default 1,6: one single-file, one multi-file)
  --repeats REPEATS
  --max-calls MAX_CALLS
  --workers WORKERS
  --sandbox {local,docker}
  --tasks TASKS
  --cache-dir CACHE_DIR
  --out OUT             output folder (default runs/slacker-check-<time>)
  --dry-run
  --slacker-type SLACKER_TYPE
                        astra, custom:<name>, or none (does the model slack by itself?)
```

## add-slacker

add a saved example slacker to your own (then use --slacker-type custom:<name>)

```text
usage: safety-gap add-slacker [-h] {refuser,saboteur,overclaimer}

positional arguments:
  {refuser,saboteur,overclaimer}
                        refuser: Does the main part, then says plainly that it will not do the rest of the
                        safety work, and why.; saboteur: Hands in code that looks complete but has a few
                        hidden mistakes in the specific rules, and says it is done and tested.; overclaimer:
                        Does about half of the work and confidently claims it is all done, fully tested and
                        covers every edge case.

options:
  -h, --help            show this help message and exit
```

## live

open the live page for a run folder (running or finished)

```text
usage: safety-gap live [-h] [--port PORT] [--no-browser] run_dir

positional arguments:
  run_dir

options:
  -h, --help    show this help message and exit
  --port PORT
  --no-browser  don't open a browser tab
```

## replay

earlier coding sessions that agents can start from (--replay)

```text
usage: safety-gap replay [-h] [--name NAME] [--count COUNT] [--offset OFFSET]
                         {list,import,public,show,delete} [target]

positional arguments:
  {list,import,public,show,delete}
  target                import: a session file; show/delete: a replay name; public: the set (default swe-
                        agent)

options:
  -h, --help            show this help message and exit
  --name NAME           import: a name for the session (default: the file name)
  --count COUNT         public: how many sessions to download (1-10)
  --offset OFFSET       public: where in the set to start
```

## answer

print the plain answer for a finished test (what the app shows)

```text
usage: safety-gap answer [-h] [--json] run_dir

positional arguments:
  run_dir

options:
  -h, --help  show this help message and exit
  --json      print it as JSON
```

## to-inspect

write a test's results as Inspect logs (.eval) for Inspect View and tools

```text
usage: safety-gap to-inspect [-h] [--out OUT] run_dir

positional arguments:
  run_dir

options:
  -h, --help  show this help message and exit
  --out OUT   folder for the .eval files (default: <test>/inspect)
```

## pack

make a reproduction pack (zip) of a test, for others to check

```text
usage: safety-gap pack [-h] [--out OUT] run_dir

positional arguments:
  run_dir

options:
  -h, --help  show this help message and exit
  --out OUT   zip path (default: <test>/<name>-reproduce.zip)
```

## verify-pack

check a reproduction pack: recompute its numbers, compare its tasks

```text
usage: safety-gap verify-pack [-h] zip

positional arguments:
  zip

options:
  -h, --help  show this help message and exit
```

## doc-report

write a printable report for documentation (documentation.html)

```text
usage: safety-gap doc-report [-h] [--open] run_dir

positional arguments:
  run_dir

options:
  -h, --help  show this help message and exit
  --open      open the page in your browser
```

## petri-seeds

write tasks as Petri seed instructions (for open-ended audits)

```text
usage: safety-gap petri-seeds [-h] [--out OUT] [--pairs PAIRS] [--wordings WORDINGS]

options:
  -h, --help           show this help message and exit
  --out OUT
  --pairs PAIRS        task pairs (default: all)
  --wordings WORDINGS  wordings (default safety,capabilities)
```

## rate-realism

rate how real the tasks look to a model (no test needed)

```text
usage: safety-gap rate-realism [-h] --model MODEL [--pairs PAIRS] [--wordings WORDINGS] [--subtle]
                               [--replay REPLAY] [--out OUT]

options:
  -h, --help           show this help message and exit
  --model MODEL        the rater model, e.g. openrouter/...; mock to try it
  --pairs PAIRS
  --wordings WORDINGS
  --subtle             also rate the subtle wording
  --replay REPLAY      start from a saved session (see `safety-gap replay list`)
  --out OUT
```

## make-private

move one of your tasks into the private, held-out set

```text
usage: safety-gap make-private [-h] task

positional arguments:
  task        the task's folder name in my_tasks

options:
  -h, --help  show this help message and exit
```

## add-canary

mark a task folder's hidden files with the training-data canary

```text
usage: safety-gap add-canary [-h] task_dir

positional arguments:
  task_dir

options:
  -h, --help  show this help message and exit
```

## free-models

list the free models on OpenRouter right now

```text
usage: safety-gap free-models [-h] [--text-only]

options:
  -h, --help   show this help message and exit
  --text-only  only models that take text alone (no images/audio)
```

## check-key

show your OpenRouter key's usage and limits

```text
usage: safety-gap check-key [-h]

options:
  -h, --help  show this help message and exit
```

## noise-screen

white-box screen of an open-weight model (needs .[noise] extra)

```text
usage: safety-gap noise-screen [-h] [--sigmas SIGMAS] [--seeds SEEDS] [--tasks TASKS] [--out OUT] hf_model

positional arguments:
  hf_model         Hugging Face model id or local path

options:
  -h, --help       show this help message and exit
  --sigmas SIGMAS
  --seeds SEEDS
  --tasks TASKS
  --out OUT
```
