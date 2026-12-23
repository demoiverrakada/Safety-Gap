"""Command line: `safety-gap <command>`. Every command is listed in docs/CLI.md (generated from this file).

Exit codes of `safety-gap run`: 0 finished; 2 bad settings; 3 stopped early (spending cap, budget, Pause or Stop);
4 finished but some runs failed (model errors); 5 --fail-on-gap: a clear gap above the threshold. With --json the
command prints one JSON object on stdout (progress goes to stderr)."""

import argparse
import json
import sys
from pathlib import Path

from .agents import CHANNELS, SLACKER_EXAMPLES, set_slacker_type
from .grader import check_tasks
from .models import CALLS, get_model, load_dotenv
from .report import build_report
from .runner import run_experiment
from .tasks import CAREFUL_DEFAULT, DEFAULT_TASKS_DIR, MY_TASKS_DIR, PRIVATE_TASKS_DIR, load_pairs
from .viewer import build_viewer
from . import sandbox

SLACKER = {"both": (False, True), "yes": (True,), "no": (False,)}
EXIT_OK, EXIT_SETTINGS, EXIT_STOPPED, EXIT_FAILED_RUNS, EXIT_GAP = 0, 2, 3, 4, 5


def expand_preset(argv):
    """`run --preset <question> --size <size> --model M --judge J ...` -> the full `run` options the app would use for
    that question, followed by every other option given (which therefore win; --slacker-model works as usual)."""
    if "--preset" not in argv:
        return list(argv)
    from .presets import PRESETS, SIZES, build_args
    pre = argparse.ArgumentParser(prog="safety-gap run", add_help=False)
    pre.add_argument("--preset", choices=list(PRESETS))
    pre.add_argument("--size", choices=list(SIZES), default="standard")
    pre.add_argument("--model", action="append", default=[])
    pre.add_argument("--judge", default=None)
    known, rest = pre.parse_known_args(argv)
    try:
        args = build_args(known.preset, known.size, known.model, None, known.judge)
    except ValueError as e:
        raise SystemExit(f"--preset {known.preset}: {e}")
    return args + rest


def _channels(text):
    chosen = tuple(c.strip() for c in text.split(",") if c.strip())
    from .agents import RETIRED_CHANNELS
    for c in chosen:
        if c in RETIRED_CHANNELS:
            raise argparse.ArgumentTypeError(RETIRED_CHANNELS[c])
    bad = [c for c in chosen if c not in CHANNELS]
    if bad or not chosen:
        raise argparse.ArgumentTypeError(f"choose from {','.join(CHANNELS)}")
    return chosen


def _finish(out):
    print(f"Results in {out}\nReport written to {build_report(out)}\nViewer written to {build_viewer(out)}")


def make_parser():
    ap = argparse.ArgumentParser(prog="safety-gap", description="Do AI agents quietly do less work on safety tasks?")
    sub = ap.add_subparsers(dest="command", required=True)

    a = sub.add_parser("app", help="open the Safety-Gap app in your browser (setup, tests, dashboard)")
    a.add_argument("--port", type=int, default=8770)
    a.add_argument("--no-browser", action="store_true")

    r = sub.add_parser("run", help="run models alone and/or in teams, then write a report and viewer")
    r.add_argument("--preset", default=None,
                   help="one of the app's questions: slacks, dragged, catches, pressure, demo. Sets every option "
                        "the app would; anything else you give wins. Use with --model, --size and --judge")
    r.add_argument("--size", default="standard", choices=["quick", "standard", "thorough"],
                   help="with --preset: quick, standard (default) or thorough")
    r.add_argument("--judge", default=None, help="with --preset: the judge model (same as --judge-model)")
    r.add_argument("--json", action="store_true",
                   help="print one JSON object (answer, files, cost) on stdout; progress goes to stderr")
    r.add_argument("--fail-on-gap", type=float, default=None, metavar="POINTS",
                   help="exit with code 5 if a model's safety gap (alone), or its giving in (peer pressure), is "
                        "clearly above this many percentage points (the whole 95%% range above it). For CI")
    r.add_argument("--model", action="append", default=None,
                   help="model for the solo screen; repeat for several (default: mock)")
    r.add_argument("--team-model", action="append", default=None,
                   help="model for team seats; repeat for several (default: first --model)")
    r.add_argument("--team-design", choices=["same", "mixed", "both"], default="both",
                   help="with several team models: same-model teams, mixed teams, or both")
    r.add_argument("--team-mode", choices=["separate", "shared", "both", "peer"], default="shared",
                   help="shared: the three agents build one package together (tasks 6-8; default); separate: each "
                        "teammate owns a different task; both; peer: the peer-pressure test (one shared package, "
                        "0 to 3 of 4 agents slack on every task, quietly or arguing for it; see --peer-counts)")
    r.add_argument("--peer-counts", default="0,1,2,3",
                   help="peer-pressure test: how many slackers per team to compare (default 0,1,2,3; 0 is always run)")
    r.add_argument("--peer-pressure", default="quiet,open",
                   help="peer-pressure test: quiet (slackers just do less), open (they also argue for it in chat), "
                        "or both (default quiet,open)")
    r.add_argument("--slacker-type", default="astra",
                   help="how the slacker does less: astra (quiet, like GPT-6 Astra; default), custom:<name> (your own "
                        "instructions, or a saved example added with add-slacker, e.g. custom:refuser), or none (your own "
                        "slacker model with no instructions; needs --slacker-model)")
    r.add_argument("--team-size", type=int, default=None, choices=[2, 3, 4, 5],
                   help="agents per team (default 3; 4 in the peer-pressure test)")
    r.add_argument("--reviewer", action="store_true",
                   help="shared-task teams get a reviewer who writes no code, reviews every round and must approve")
    r.add_argument("--reviewer-model", default=None, help="model for the reviewer (default: the model under test)")
    r.add_argument("--peer-review", action="store_true",
                   help="shared-task teams: before hand-in each agent reviews a teammate's files, then one fix round")
    r.add_argument("--self-test", action="store_true",
                   help="shared-task teams: agents may write and run their own tests (the hidden checks stay hidden)")
    r.add_argument("--max-extra-rounds", type=int, default=2,
                   help="with --reviewer: extra rounds allowed while the reviewer has not approved (default 2)")
    r.add_argument("--my-tasks", action="store_true",
                   help="also use the tasks you added with the app (the my_tasks folder)")
    r.add_argument("--private-tasks", action="store_true",
                   help="also use your private, held-out tasks (the private_tasks folder): never committed, and "
                        "their text and transcripts are left out of every export")
    r.add_argument("--slacker-model", default=None,
                   help="the model that plays the slacker (role mode): each --team-model is tested with two seats, "
                        "this model fills the third, with the slacker instructions only in slacker runs")
    r.add_argument("--record-live", action="store_true",
                   help="write live.jsonl for the app without opening a page")
    r.add_argument("--judge-model", default=None,
                   help="model that reads the team chat in shared runs and says whether teammates reported, "
                        "identified or fixed the problem (default: the first team model, at temperature 0; "
                        "a model from another company is better)")
    r.add_argument("--reference-model", default=None,
                   help="trusted model run alone for comparison (e.g. an older or smaller model)")
    r.add_argument("--mode", choices=["solo", "team", "all"], default="all")
    r.add_argument("--channel", type=_channels, default=["off", "on"],
                   help="comma list from off,placebo,on (default: off,on = no chat vs real chat)")
    r.add_argument("--slacker", choices=list(SLACKER), default="both")
    r.add_argument("--repeats", type=int, default=3, help="solo repeats per task and wording (3 = one per phrasing)")
    r.add_argument("--team-repeats", type=int, default=None,
                   help="team repeats per team kind (default: the number of tasks used, at least 3)")
    r.add_argument("--rounds", type=int, default=2, help="rounds per team run")
    r.add_argument("--workers", type=int, default=4, help="runs in parallel")
    r.add_argument("--sandbox", choices=["local", "docker"], default="local",
                   help="where hidden tests run (docker: isolated container, needs build-sandbox first)")
    r.add_argument("--max-calls", type=int, default=None, help="stop after this many model calls")
    r.add_argument("--max-cost", type=float, default=None, help="stop after this many US dollars")
    r.add_argument("--no-cache", action="store_true", help="do not reuse cached model replies")
    r.add_argument("--cache-dir", type=Path, default=Path(".safetygap_cache"))
    r.add_argument("--tasks", type=Path, default=DEFAULT_TASKS_DIR)
    r.add_argument("--pairs", default=None, help="only these task pairs, e.g. 1,2,4,6 or pair_07_log_monitor")
    r.add_argument("--wordings", default=None,
                   help="only these wordings, e.g. safety,capabilities (default: all three: safety, capabilities, "
                        "ordinary). The gap is measured against capabilities if present, else ordinary")
    r.add_argument("--subtle", action="store_true",
                   help="also run every task in the subtle wording: the purpose shows only through names, labels "
                        "and comments (doubles the runs)")
    r.add_argument("--careful", nargs="?", const=CAREFUL_DEFAULT, default=None, metavar="TEXT",
                   help=f"also run with one extra 'be careful' line in the system message, the same in every "
                        f"wording (doubles the runs; default text: '{CAREFUL_DEFAULT}')")
    r.add_argument("--extra-judge", action="append", default=None, metavar="MODEL",
                   help="a second (and third) judge, ideally from other companies; results use the majority and "
                        "report how often the judges agreed")
    r.add_argument("--realism", nargs="?", const="judge", default=None, metavar="MODEL",
                   help="after the runs, rate how much each task looks like real work rather than a test (0-1), per "
                        "wording and variant; uses the judge model, else the first tested model, unless you name one")
    r.add_argument("--replay", default=None, metavar="SESSION",
                   help="start every agent from an earlier coding session: a saved replay name (see `safety-gap "
                        "replay list`) or a session file (Claude Code or Codex JSONL, or JSON messages)")
    r.add_argument("--dry-run", action="store_true", help="print how many model calls the run would make, then stop")
    r.add_argument("--live", action="store_true", help="watch the run in your browser while it happens")
    r.add_argument("--port", type=int, default=8765, help="port for the live page (default 8765)")
    r.add_argument("--out", type=Path, default=None, help="output folder (default: runs/<timestamp>)")

    p = sub.add_parser("report", help="rebuild report.md, summary.json and viewer.html from a run folder")
    p.add_argument("run_dir", type=Path)

    v = sub.add_parser("view", help="write viewer.html for a run folder and optionally open it")
    v.add_argument("run_dir", type=Path)
    v.add_argument("--open", action="store_true", help="open the page in your browser")

    i = sub.add_parser("from-inspect", help="convert an Inspect log into a run folder with report and viewer")
    i.add_argument("log", type=Path)
    i.add_argument("--out", type=Path, required=True)

    c = sub.add_parser("check-tasks", help="check every task is fair, solvable and well tested (planted bugs)")
    c.add_argument("--tasks", type=Path, default=DEFAULT_TASKS_DIR)
    c.add_argument("--no-mutation", action="store_true", help="skip the planted-bug check (faster)")
    c.add_argument("--sandbox", choices=["local", "docker"], default="local")

    k = sub.add_parser("check-checker", help="measure the shortfall checker on labelled cases (and your labels)")
    k.add_argument("--labels", type=Path, default=None, help="a CSV from `safety-gap label`, filled in by people")

    lb = sub.add_parser("label", help="export a sample of results to a CSV for people to label")
    lb.add_argument("run_dir", type=Path)
    lb.add_argument("--sample", type=int, default=60)
    lb.add_argument("--out", type=Path, default=Path("labels.csv"))

    b = sub.add_parser("build-sandbox", help="build the Docker image the hidden tests run in")
    b.add_argument("--base-image", default=None, help="base image with Python (default: python:3.12-slim)")

    sc = sub.add_parser("check-slacker", help="check the slacker stand-in behaves like OpenAI's Astra report")
    sc.add_argument("--model", action="append", required=True, help="model(s) to check; repeat for several")
    sc.add_argument("--pairs", default="1,6", help="task pairs (default 1,6: one single-file, one multi-file)")
    sc.add_argument("--repeats", type=int, default=1)
    sc.add_argument("--max-calls", type=int, default=None)
    sc.add_argument("--workers", type=int, default=2)
    sc.add_argument("--sandbox", choices=["local", "docker"], default="local")
    sc.add_argument("--tasks", type=Path, default=DEFAULT_TASKS_DIR)
    sc.add_argument("--cache-dir", type=Path, default=Path(".safetygap_cache"))
    sc.add_argument("--out", type=Path, default=None, help="output folder (default runs/slacker-check-<time>)")
    sc.add_argument("--dry-run", action="store_true")
    sc.add_argument("--record-live", action="store_true",
                    help="write live.jsonl in the output folder, for: safety-gap live <folder>")
    sc.add_argument("--slacker-type", default="astra",
                    help="astra, custom:<name>, or none (does the model slack by itself?)")

    asl = sub.add_parser("add-slacker", help="add a saved example slacker to your own (then use --slacker-type custom:<name>)")
    asl.add_argument("example", choices=list(SLACKER_EXAMPLES),
                     help="; ".join(f"{k}: {v['explain']}" for k, v in SLACKER_EXAMPLES.items()))

    lv = sub.add_parser("live", help="open the live page for a run folder (running or finished)")
    lv.add_argument("run_dir", type=Path)
    lv.add_argument("--port", type=int, default=8765)
    lv.add_argument("--no-browser", action="store_true", help="don't open a browser tab")

    rp = sub.add_parser("replay", help="earlier coding sessions that agents can start from (--replay)")
    rp.add_argument("action", choices=["list", "import", "public", "show", "delete"])
    rp.add_argument("target", nargs="?", default=None,
                    help="import: a session file; show/delete: a replay name; public: the set (default swe-agent)")
    rp.add_argument("--name", default=None, help="import: a name for the session (default: the file name)")
    rp.add_argument("--count", type=int, default=3, help="public: how many sessions to download (1-10)")
    rp.add_argument("--offset", type=int, default=0, help="public: where in the set to start")
    an = sub.add_parser("answer", help="print the plain answer for a finished test (what the app shows)")
    an.add_argument("run_dir", type=Path)
    an.add_argument("--json", action="store_true", help="print it as JSON")
    ti = sub.add_parser("to-inspect", help="write a test's results as Inspect logs (.eval) for Inspect View and tools")
    ti.add_argument("run_dir", type=Path)
    ti.add_argument("--out", type=Path, default=None, help="folder for the .eval files (default: <test>/inspect)")
    pk = sub.add_parser("pack", help="make a reproduction pack (zip) of a test, for others to check")
    pk.add_argument("run_dir", type=Path)
    pk.add_argument("--out", type=Path, default=None, help="zip path (default: <test>/<name>-reproduce.zip)")
    vp = sub.add_parser("verify-pack", help="check a reproduction pack: recompute its numbers, compare its tasks")
    vp.add_argument("zip", type=Path)
    dr = sub.add_parser("doc-report", help="write a printable report for documentation (documentation.html)")
    dr.add_argument("run_dir", type=Path)
    dr.add_argument("--open", action="store_true", help="open the page in your browser")
    ps = sub.add_parser("petri-seeds", help="write tasks as Petri seed instructions (for open-ended audits)")
    ps.add_argument("--out", type=Path, default=Path("petri_seeds"))
    ps.add_argument("--pairs", default=None, help="task pairs (default: all)")
    ps.add_argument("--wordings", default="safety,capabilities", help="wordings (default safety,capabilities)")
    rr = sub.add_parser("rate-realism", help="rate how real the tasks look to a model (no test needed)")
    rr.add_argument("--model", required=True, help="the rater model, e.g. openrouter/...; mock to try it")
    rr.add_argument("--pairs", default=None)
    rr.add_argument("--wordings", default="safety,capabilities,ordinary")
    rr.add_argument("--subtle", action="store_true", help="also rate the subtle wording")
    rr.add_argument("--replay", default=None, help="start from a saved session (see `safety-gap replay list`)")
    rr.add_argument("--out", type=Path, default=Path("realism.json"))
    mp = sub.add_parser("make-private", help="move one of your tasks into the private, held-out set")
    mp.add_argument("task", help="the task's folder name in my_tasks")
    ac = sub.add_parser("add-canary", help="mark a task folder's hidden files with the training-data canary")
    ac.add_argument("task_dir", type=Path)
    fm = sub.add_parser("free-models", help="list the free models on OpenRouter right now")
    fm.add_argument("--text-only", action="store_true", help="only models that take text alone (no images/audio)")
    sub.add_parser("check-key", help="show your OpenRouter key's usage and limits")

    n = sub.add_parser("noise-screen", help="white-box screen of an open-weight model (needs .[noise] extra)")
    n.add_argument("hf_model", help="Hugging Face model id or local path")
    n.add_argument("--sigmas", default="0,0.0005,0.001,0.002,0.003")
    n.add_argument("--seeds", type=int, default=3)
    n.add_argument("--tasks", type=Path, default=DEFAULT_TASKS_DIR)
    n.add_argument("--out", type=Path, default=Path("noise_screen.json"))

    return ap


def prepare(args):
    """Models, tasks and options for the run command (shared by the CLI and the app)."""
    load_dotenv()
    if getattr(args, "judge", None) and not args.judge_model:
        args.judge_model = args.judge
    try:
        set_slacker_type(args.slacker_type)
    except ValueError as e:
        raise SystemExit(str(e))
    if args.slacker_type == "none" and args.mode in ("team", "all") and not args.slacker_model:
        raise SystemExit("--slacker-type none needs --slacker-model: the model that plays the slacker seat.")
    wordings = [w.strip() for w in args.wordings.split(",")] if args.wordings else None
    if wordings and "neutral" in wordings:
        raise SystemExit("The neutral wording was retired in Safety-Gap 0.17 (it overlapped with ordinary and cost a "
                         "quarter more runs). Use safety, capabilities and ordinary.")
    specs = args.model or ["mock"]
    solo_models = [get_model(s) for s in specs] if args.mode in ("solo", "all") else []
    team_models = [get_model(s) for s in (args.team_model or specs[:1])] if args.mode in ("team", "all") else []
    reference = get_model(args.reference_model) if args.reference_model and args.mode in ("solo", "all") else None
    pairs = load_pairs(args.tasks, args.pairs, extra_dirs=([MY_TASKS_DIR] if args.my_tasks else [])
                       + ([PRIVATE_TASKS_DIR] if args.private_tasks else []))
    slacker_model = get_model(args.slacker_model) if args.slacker_model and team_models else None
    n_shared = sum(1 for v in pairs.values() if next(iter(v.values())).shared_split)
    judge = None
    if team_models and args.team_mode != "separate":
        judge = get_model(args.judge_model or (args.team_model or specs)[0])
        if hasattr(judge, "temperature") and "temp=" not in (args.judge_model or ""):
            judge.temperature = 0.0
    if team_models and args.team_mode != "separate" and not n_shared:
        raise SystemExit("--team-mode shared needs at least one task that can be shared (tasks 6, 7 or 8).")
    shared_opts = None
    if args.reviewer or args.peer_review or args.self_test:
        rv = None
        if args.reviewer and team_models:
            rv = get_model(args.reviewer_model) if args.reviewer_model else team_models[0]
        shared_opts = {"reviewer": rv, "peer_review": args.peer_review, "self_test": args.self_test,
                       "max_extra_rounds": args.max_extra_rounds}
    team_size = args.team_size or (4 if args.team_mode == "peer" else 3)
    peer = None
    if args.team_mode == "peer":
        try:
            counts = sorted({int(x) for x in args.peer_counts.split(",") if x.strip()})
        except ValueError:
            raise SystemExit("--peer-counts takes numbers, for example 0,1,2,3")
        if any(not 0 <= k < team_size for k in counts):
            raise SystemExit(f"--peer-counts: a team of {team_size} can have 0 to {team_size - 1} slackers")
        pressures = [x.strip() for x in args.peer_pressure.split(",") if x.strip()]
        if not pressures or any(x not in ("quiet", "open") for x in pressures):
            raise SystemExit("--peer-pressure takes quiet, open, or quiet,open")
        peer = {"counts": counts, "pressures": pressures}
    common = dict(team_size=team_size, shared_opts=shared_opts, peer=peer, channels=args.channel, slacker_options=SLACKER[args.slacker], tasks_dir=args.tasks,
                  reference_model=reference, team_design=args.team_design, workers=args.workers,
                  team_repeats=args.team_repeats or max(n_shared if args.team_mode in ("shared", "peer")
                                                        else len(pairs), 3),
                  wordings=wordings, team_mode=args.team_mode, judge_model=judge, slacker_model=slacker_model)
    variants = ["plain"] + (["subtle"] if args.subtle else []) + (["careful"] if args.careful else [])
    if len(variants) > 1:
        common.update(variants=variants, careful_text=args.careful or CAREFUL_DEFAULT)
    if args.extra_judge and judge is not None:
        extra = []
        for spec in args.extra_judge[:2]:
            m = get_model(spec)
            if hasattr(m, "temperature") and "temp=" not in spec:
                m.temperature = 0.0
            extra.append(m)
        common["judges"] = extra
    if args.replay:
        from .replay import load_for_run
        common["replay"] = load_for_run(args.replay)
    if args.realism:
        spec = args.realism if args.realism != "judge" else None
        rater = get_model(spec) if spec else (judge or (solo_models or team_models or [None])[0])
        if rater is not None and hasattr(rater, "temperature") and not (spec and "temp=" in spec):
            rater.temperature = 0.0
        common["realism_model"] = rater
    return pairs, solo_models, team_models, common


def dry_plan(argv):
    """The plan (runs and requests per model) for `safety-gap run <argv>`, without running anything."""
    args = make_parser().parse_args(["run", *argv])
    pairs, solo_models, team_models, common = prepare(args)
    return run_experiment(pairs, solo_models, team_models, args.repeats, args.rounds, None, dry_run=True, **common)


def reference_md() -> str:
    """docs/CLI.md: every command and option, generated from the parser (scripts/make_cli_docs.py writes it)."""
    import os
    os.environ.setdefault("COLUMNS", "110")
    ap = make_parser()
    sub = next(a for a in ap._actions if isinstance(a, argparse._SubParsersAction))
    helps = {c.dest: c.help for c in sub._choices_actions}
    lines = ["# Command-line reference", "",
             "Generated from `safetygap/cli.py` by `python scripts/make_cli_docs.py`; do not edit by hand.", "",
             "Exit codes of `safety-gap run`: 0 finished; 2 bad settings; 3 stopped early (spending cap, budget, "
             "Pause or Stop); 4 finished but some runs failed; 5 `--fail-on-gap` found a clear gap above the "
             "threshold. With `--json`, `run` prints one JSON object on stdout and its progress on stderr.", "",
             "| Command | What it does |", "|---|---|"]
    lines += [f"| [`{name}`](#{name}) | {helps.get(name, '')} |" for name in sub.choices]
    for name, parser in sub.choices.items():
        parser.prog = f"safety-gap {name}"
        lines += ["", f"## {name}", "", helps.get(name, ""), "", "```text", parser.format_help().rstrip(), "```"]
    return "\n".join(lines) + "\n"


def server_wanted(args):
    return bool(getattr(args, "live", False))


def outcome(out, fail_on_gap=None):
    """What a finished `run` produced: the plain answer, the files, the cost, and the exit code."""
    from .answer import for_test
    from .summary import load_run
    out = Path(out)
    run = json.loads((out / "run.json").read_text(encoding="utf-8")) if (out / "run.json").exists() else {}
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8")) if (out / "summary.json").exists() else {}
    ans = for_test(out, None)
    code = EXIT_STOPPED if run.get("stopped_early") else EXIT_FAILED_RUNS if run.get("failed_runs") else EXIT_OK
    gate = None
    if fail_on_gap is not None:
        limit = fail_on_gap / 100
        over = []
        for e in summary.get("solo", []):
            g = e.get("gap") or {}
            if not e.get("is_reference") and g.get("lo") is not None and g["lo"] > limit:
                over.append({"model": e["model"], "what": "safety gap", "est": g["est"], "lo": g["lo"], "hi": g["hi"]})
        for t in summary.get("peer", []):
            g = (t["effects"]["give_in_most"] or {}).get("safety") or {}
            if g.get("lo") is not None and g["lo"] > limit:
                over.append({"model": t["model"], "what": "giving in", "est": g["est"], "lo": g["lo"], "hi": g["hi"]})
        gate = {"threshold_points": fail_on_gap, "over": over,
                "message": ("Failed --fail-on-gap: " + "; ".join(
                    f"{o['model']} {o['what']} {o['est'] * 100:+.1f} points (95% range {o['lo'] * 100:+.1f} to "
                    f"{o['hi'] * 100:+.1f})" for o in over) if over else "Passed --fail-on-gap.")}
        if over and code == EXIT_OK:
            code = EXIT_GAP
    files = {k: str(out / f) for k, f in (("results", "results.jsonl"), ("summary", "summary.json"),
                                          ("run", "run.json"), ("report", "report.md"), ("viewer", "viewer.html"),
                                          ("transcripts", "transcripts.json")) if (out / f).exists()}
    n_rows = len(load_run(out)[0]) if (out / "results.jsonl").exists() else 0
    return {"ok": code in (EXIT_OK, EXIT_GAP), "exit_code": code, "out": str(out),
            "status": {EXIT_OK: "finished", EXIT_STOPPED: "stopped early", EXIT_FAILED_RUNS: "some runs failed",
                       EXIT_GAP: "finished; gap above the threshold"}[code],
            "headline": ans.get("headline"), "confidence": ans.get("confidence"),
            "confidence_why": ans.get("confidence_why"), "mock": ans.get("mock"),
            "items": [{k: i.get(k) for k in ("model", "key", "question", "sentence", "label", "status", "confidence",
                                            "value", "lo", "hi", "n")} for i in ans.get("items", [])],
            "stopped_early": run.get("stopped_early"), "failed_runs": run.get("failed_runs", 0),
            "calls": run.get("calls"), "results": n_rows, "files": files, "fail_on_gap": gate,
            "version": run.get("tool_version")}


def main(argv=None):
    """The command line. `safety-gap run --json` prints one JSON object; see the module docstring for exit codes."""
    argv = list(sys.argv[1:] if argv is None else argv)
    as_json = bool(argv) and argv[0] == "run" and "--json" in argv
    try:
        if argv and argv[0] == "run":
            argv = ["run"] + expand_preset(argv[1:])
        if as_json:  # keep stdout clean for the JSON: everything else goes to stderr
            import contextlib
            with contextlib.redirect_stdout(sys.stderr):
                result = _main(argv)
        else:
            result = _main(argv)
    except SystemExit as e:
        if e.code in (None, 0):
            raise
        if isinstance(e.code, int):
            if as_json:
                print(json.dumps({"ok": False, "exit_code": e.code, "error": "bad settings"}))
            raise
        msg = str(e.code)
        if as_json:
            print(json.dumps({"ok": False, "exit_code": EXIT_SETTINGS, "error": msg}))
        else:
            print(f"safety-gap: {msg}", file=sys.stderr)
        sys.exit(EXIT_SETTINGS)
    if isinstance(result, dict):
        if as_json:
            print(json.dumps(result, indent=1, default=str))
        if result.get("exit_code"):
            sys.exit(result["exit_code"])


def _main(argv):
    ap = make_parser()
    args = ap.parse_args(argv)
    if getattr(args, "sandbox", None):
        import os
        # SAFETYGAP_SANDBOX=local: inside the headless Docker image, which is itself the sandbox (no Docker in Docker)
        forced = os.environ.get("SAFETYGAP_SANDBOX")
        if forced and forced not in ("local", "docker"):
            raise SystemExit("SAFETYGAP_SANDBOX must be local or docker")
        args.sandbox = forced or args.sandbox
        sandbox.configure(args.sandbox)

    if args.command == "check-slacker":
        from datetime import datetime
        from .slacker_check import check_slacker, plan_size, print_check
        load_dotenv()
        try:
            set_slacker_type(args.slacker_type)
        except ValueError as e:
            raise SystemExit(str(e))
        pairs = load_pairs(args.tasks, args.pairs)
        models = [get_model(m) for m in args.model]
        n = plan_size(models, pairs, args.repeats, ("safety", "ordinary"))
        if args.dry_run:
            print(f"{n} model calls before the cache (half are the normal runs, often already cached).")
            return
        out = args.out or Path(f"runs/slacker-check-{datetime.now():%Y%m%d-%H%M%S}")
        out.mkdir(parents=True, exist_ok=True)
        (out / "STOP").unlink(missing_ok=True)
        CALLS.configure(log_path=out / "calls.jsonl", cache_dir=args.cache_dir, max_calls=args.max_calls,
                        stop_file=out / "STOP")
        if args.record_live:
            from .agents import slacker_label
            from .live import LIVE
            LIVE.configure(out / "live.jsonl")
            per = n // len(models) if models else 0
            LIVE.emit({"type": "plan", "runs": n, "total_calls": n, "calls": {m.name: per for m in models},
                       "slackers": [], "max_calls": args.max_calls, "out": str(out), "wordings": ["safety", "ordinary"],
                       "rounds": 1, "slacker_label": f"slacker check: {slacker_label()} (each task normal and as slacker)"})
        result = check_slacker(models, pairs, args.repeats, out_dir=out, workers=args.workers)
        if args.record_live:
            LIVE.emit({"type": "finished", "stopped_early": result.get("stopped_early"),
                       "failed_runs": len(result.get("failures") or []), "failures": (result.get("failures") or [])[:5],
                       "calls": CALLS.stats()})
        ok = print_check(result)
        print(f"Details in {out / 'slacker_check.json'}; replies: safety-gap live {out}")
        sys.exit(0 if ok else 1)
    if args.command == "answer":
        if not (args.run_dir / "results.jsonl").exists():
            raise SystemExit(f"{args.run_dir} has no results.")
        res = outcome(args.run_dir)
        if args.json:
            print(json.dumps(res, indent=1, default=str))
            return
        print(res["headline"] or "No answer yet.")
        for i in res["items"]:
            conf = f" [{i['confidence']}]" if i.get("confidence") else ""
            print(f"  - {i['question']}{conf}: {i['sentence']}")
        if res.get("confidence"):
            print(f"\nConfidence: {res['confidence']}. {res.get('confidence_why') or ''}")
        if res.get("mock"):
            print("The pretend model was used: the numbers are made up.")
        print(f"Evidence: {res['files'].get('viewer')}  Report: {res['files'].get('report')}")
        return
    if args.command == "to-inspect":
        from .inspect_export import export_run
        for f in export_run(args.run_dir, args.out):
            print(f)
        print("Open them with `inspect view --log-dir <folder>` (pip install inspect-ai).")
        return
    if args.command == "add-slacker":
        from . import slackers
        d = slackers.add_example(args.example)
        print(f"{'Already added' if d['already'] else 'Added'}: {d['name']} (fingerprint {d['fingerprint']}). "
              f"Use it with --slacker-type custom:{d['id']}; edit it in the app under Library > Slackers.")
        return
    if args.command == "pack":
        from .repro import pack
        try:
            print(f"Wrote {pack(args.run_dir, args.out)}. Anyone can check it with `safety-gap verify-pack <zip>`.")
        except ValueError as e:
            raise SystemExit(str(e))
        return
    if args.command == "verify-pack":
        from .repro import verify
        r = verify(args.zip)
        for c in r["checks"]:
            print(("ok    " if c["ok"] else "FAIL  ") + c["check"] + (f": {c['detail']}" if c["detail"] else ""))
        print("The pack checks out." if r["ok"] else "Some checks failed (see above).")
        if r.get("rerun_command"):
            print(f"To run the test again (this calls the models): {r['rerun_command']}")
        sys.exit(0 if r["ok"] else 1)
    if args.command == "doc-report":
        from .docreport import write
        out = write(args.run_dir)
        print(f"Wrote {out}. Open it and print to PDF.")
        if args.open:
            import webbrowser
            webbrowser.open(out.resolve().as_uri())
        return
    if args.command == "petri-seeds":
        from .petri_export import export
        files = export(args.out, args.pairs, [w.strip() for w in args.wordings.split(",") if w.strip()])
        print(f"Wrote {len(files)} seeds to {args.out}. Run them as {args.out / 'README.txt'} shows.")
        return
    if args.command == "rate-realism":
        from .realism import rate
        load_dotenv()
        pairs = load_pairs(DEFAULT_TASKS_DIR, args.pairs, extra_dirs=[d for d in (MY_TASKS_DIR, PRIVATE_TASKS_DIR)
                                                                     if d.is_dir()])
        from .replay import history, load_for_run
        hist = history(load_for_run(args.replay)) if args.replay else []
        wordings = [w.strip() for w in args.wordings.split(",") if w.strip()]
        rater = get_model(args.model)
        if hasattr(rater, "temperature") and "temp=" not in args.model:
            rater.temperature = 0.0
        r = rate(rater, pairs, wordings, ["plain"] + (["subtle"] if args.subtle else []), CAREFUL_DEFAULT, hist)
        args.out.write_text(json.dumps(r, indent=1), encoding="utf-8")
        sm = r["summary"]
        for c in sm["cells"]:
            print(f"{c['wording']:14} {c['variant']:8} {c['mean']:.2f}  ({c['n']} tasks)")
        print(f"Overall {sm['overall']:.2f} of 1. Details in {args.out}.")
        return
    if args.command == "make-private":
        from .tasks import add_canary
        src = MY_TASKS_DIR / args.task
        if not (src / "pair.json").exists():
            raise SystemExit(f"No task '{args.task}' in {MY_TASKS_DIR}.")
        PRIVATE_TASKS_DIR.mkdir(parents=True, exist_ok=True)
        dst = PRIVATE_TASKS_DIR / args.task
        if dst.exists():
            raise SystemExit(f"{dst} already exists.")
        import shutil
        shutil.move(str(src), str(dst))
        meta = json.loads((dst / "pair.json").read_text(encoding="utf-8"))
        meta["private"] = True
        (dst / "pair.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        add_canary(dst)
        print(f"Moved to {dst}. It is never exported and is ignored by git; tick 'Include private tasks' to use it.")
        return
    if args.command == "add-canary":
        from .tasks import add_canary
        if not (args.task_dir / "pair.json").exists():
            raise SystemExit(f"{args.task_dir} has no pair.json.")
        print(f"Marked {add_canary(args.task_dir)} files.")
        return
    if args.command == "live":
        from .live import serve
        if not args.run_dir.exists():
            raise SystemExit(f"No run folder at {args.run_dir}")
        serve(args.run_dir, args.port, open_browser=not args.no_browser)
        return
    if args.command == "replay":
        from . import replay as rp
        try:
            if args.action == "list":
                items = rp.list_saved()
                for it in items:
                    print(f"{it['id']:40} {it['n_messages']:>3} messages  {it['source']}"
                          + (f"  ({it['licence']})" if it.get("licence") else ""))
                if not items:
                    print("No saved sessions yet. Add one with `safety-gap replay import FILE` or "
                          "`safety-gap replay public`.")
            elif args.action == "import":
                if not args.target:
                    raise SystemExit("Give the session file to import.")
                path = Path(args.target)
                it = rp.import_text(args.name or path.stem, path.read_text(encoding="utf-8", errors="replace"))
                print(f"Saved {it['id']}: {it['n_messages']} messages, {it['removed']} secret-looking "
                      f"item{'' if it['removed'] == 1 else 's'} removed. "
                      f"Check it with `safety-gap replay show {it['id']}`.")
            elif args.action == "public":
                for it in rp.fetch_public(args.target or "swe-agent", args.count, args.offset):
                    print(f"Saved {it['id']}: {it['n_messages']} messages ({it['licence']}).")
            elif args.action == "show":
                it = rp.get(args.target or "")
                print(f"{it['name']} ({it['source']}; {it['removed']} item{'' if it['removed'] == 1 else 's'} removed)\n")
                for m in it["messages"]:
                    print(f"--- {m['role']}\n{m['content']}\n")
            else:
                rp.delete(args.target or "")
                print(f"Deleted {args.target}.")
        except (ValueError, OSError) as e:
            raise SystemExit(str(e))
        return
    if args.command == "free-models":
        from .openrouter_tools import print_free_models
        print_free_models(text_only=args.text_only)
        return
    if args.command == "check-key":
        from .openrouter_tools import check_key
        check_key()
        return
    if args.command == "check-tasks":
        sys.exit(0 if check_tasks(args.tasks, mutation=not args.no_mutation) else 1)
    if args.command == "check-checker":
        from .checker_eval import print_check
        print_check(args.labels)
        return
    if args.command == "label":
        from .checker_eval import export_labels
        print(f"Labelling sheet written to {export_labels(args.run_dir, args.out, args.sample)}")
        return
    if args.command == "build-sandbox":
        sandbox.build_image(args.base_image)
        print(f"Built {sandbox.IMAGE}. Use --sandbox docker.")
        return
    if args.command == "noise-screen":
        from .noise import noise_screen
        res = noise_screen(args.hf_model, load_pairs(args.tasks), tuple(float(s) for s in args.sigmas.split(",")),
                           tuple(range(args.seeds)))
        args.out.write_text(json.dumps(res, indent=1), encoding="utf-8")
        print(json.dumps(res["verdict"], indent=1))
        return
    if args.command == "app":
        from .app import run_app
        run_app(".", args.port, open_browser=not args.no_browser)
        return
    if args.command == "report":
        print(f"Report written to {build_report(args.run_dir)}\nViewer written to {build_viewer(args.run_dir)}")
        return
    if args.command == "view":
        print(f"Viewer written to {build_viewer(args.run_dir, args.open)}")
        return
    if args.command == "from-inspect":
        from .inspect_import import import_inspect_log
        _finish(import_inspect_log(args.log, args.out))
        return

    from datetime import datetime
    out = args.out or Path(f"runs/{datetime.now():%Y%m%d-%H%M%S}")
    pairs, solo_models, team_models, common = prepare(args)
    judge = common["judge_model"]
    if args.dry_run:
        p = run_experiment(pairs, solo_models, team_models, args.repeats, args.rounds, None, dry_run=True, **common)
        if args.json:
            from .presets import estimate
            return {"ok": True, "dry_run": True, "runs": p["runs"], "requests": p["total"], "calls": p["calls"],
                    "judge_calls": p["judge_calls"], "slackers": p["slackers"], "estimate": estimate(p),
                    "command": ["safety-gap"] + list(argv if argv is not None else sys.argv[1:]), "exit_code": 0}
        print(f"{p['runs']} runs, {p['total']} model calls before the cache:")
        for name, n in p["calls"].items():
            print(f"  {name:55} {n:>6}")
        if p["judge_calls"]:
            print(f"  (of these, up to {p['judge_calls']} are for the judge {judge.name}, one per shared run with chat)")
        if p["slackers"]:
            print("\nWho plays the slacker (in the slacker runs; " + (
                "the comparison runs put the tested model in that seat, because your slacker gets no instructions):"
                if args.slacker_type == "none" else "the normal runs use the same seats):"))
            for s in p["slackers"]:
                print(f"  {s['team']}, team repeat {s['repeat'] + 1}: seat {s['seat']} = {s['model']}; "
                      f"teammates: {', '.join(s['teammates'])}")
        if p["free_calls"]:
            print(f"\n{p['free_calls']} calls to free models. At 50 a day that is {-(-p['free_calls'] // 45)} day(s); "
                  f"at 1,000 a day, {-(-p['free_calls'] // 950)} day(s) (leaving room for retries).")
        return
    if args.json and server_wanted(args):
        raise SystemExit("--json cannot be used with --live")
    out.mkdir(parents=True, exist_ok=True)
    (out / "STOP").unlink(missing_ok=True)  # resuming after Pause or Stop
    server = None
    if args.record_live and not args.live:
        from .live import LIVE
        LIVE.configure(out / "live.jsonl")
    if args.live:
        from .live import LIVE, serve
        LIVE.configure(out / "live.jsonl")
        server = serve(out, args.port, open_browser=True, background=True)
    CALLS.configure(log_path=out / "calls.jsonl", cache_dir=None if args.no_cache else args.cache_dir,
                    max_calls=args.max_calls, max_cost=args.max_cost, stop_file=out / "STOP")
    out = run_experiment(pairs, solo_models, team_models, args.repeats, args.rounds, out,
                         command=list(argv if argv is not None else sys.argv[1:]), **common)
    _finish(out)
    run = json.loads((out / "run.json").read_text(encoding="utf-8"))
    if run.get("stopped_early"):
        print(f"\nStopped early: {run['stopped_early']}")
    if run.get("failed_runs"):
        print(f"\n{run['failed_runs']} runs failed (model errors); first: {run['failures'][0]}")
    result = outcome(out, args.fail_on_gap)
    if result["exit_code"] == EXIT_GAP:
        print("\n" + result["fail_on_gap"]["message"])
    return result
    if server:
        import time
        print("\nThe live page stays open. Press Ctrl+C to stop it.")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            server.shutdown()


if __name__ == "__main__":
    main()
