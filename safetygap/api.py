"""Use Safety-Gap from Python: run a test, read its answer and data, or plan one without spending anything.

    import safetygap as sg

    r = sg.run("slacks", models=["mock"], size="quick", sandbox="local")   # the pretend model: free, no key
    print(r.headline)                 # the plain answer, as in the app
    r.items                           # one entry per question and model: sentence, value, 95% range, confidence
    r.summary["solo"][0]["gap"]       # every number behind it
    df = r.to_pandas()                # one row per agent per run (needs pandas)

    sg.plan("pressure", models=["openrouter:<model>"], judge="openrouter:<judge>")  # runs, requests, rough cost
    r = sg.load("runs/<test>")       # a finished test, from the app or the command line

Every call is the same as a `safety-gap run` command (r.command shows it), so a test started here can be run again
from the shell, and the other way round. Questions are the app's: sg.questions() lists them.
"""

import contextlib
import io
import json
from datetime import datetime
from pathlib import Path

from .presets import PRESETS, SIZES, build_args


def questions():
    """The questions the app asks, with what each needs and costs per size."""
    return [{"id": k, "title": v["title"], "explain": v["explain"], "needs": list(v["needs"]),
             "sizes": {s: dict(c) for s, c in v["sizes"].items()}} for k, v in PRESETS.items()]


def _flags(options):
    """{"rounds": 3, "subtle": True, "extra_judge": ["a", "b"]} -> ["--rounds", "3", "--subtle", "--extra-judge", ...]."""
    out = []
    for k, v in (options or {}).items():
        flag = "--" + k.replace("_", "-")
        if v is None or v is False:
            continue
        if v is True:
            out.append(flag)
        elif isinstance(v, (list, tuple)):
            for x in v:
                out += [flag, str(x)]
        else:
            out += [flag, str(v)]
    return out


def command(question=None, models=(), size="standard", judge=None, slacker=None, *, sandbox=None, max_cost=None,
            options=None, args=()):
    """The `safety-gap run` options for these settings (without the program name)."""
    models = [models] if isinstance(models, str) else list(models or ())
    if question is not None:
        if question not in PRESETS:
            raise ValueError(f"unknown question '{question}'; choose from {', '.join(PRESETS)}")
        if size not in SIZES:
            raise ValueError(f"unknown size '{size}'; choose from {', '.join(SIZES)}")
        argv = build_args(question, size, models, slacker, judge, max_cost)
    else:
        argv = [x for m in models for x in ("--model", m)]
        argv += ["--judge-model", judge] if judge else []
        argv += ["--slacker-model", slacker] if slacker else []
        argv += ["--max-cost", str(max_cost)] if max_cost else []
    argv += _flags(options)
    if sandbox:
        argv += ["--sandbox", sandbox]
    return argv + [str(a) for a in args]


def plan(question=None, models=(), size="standard", judge=None, slacker=None, **kw):
    """How many runs and model requests a test would make, and its rough cost and time. Spends nothing."""
    from .cli import _main
    with contextlib.redirect_stdout(io.StringIO()):
        res = _main(["run", *command(question, models, size, judge, slacker, **kw), "--dry-run", "--json"])
    return res


def run(question=None, models=(), size="standard", judge=None, slacker=None, *, out=None, sandbox=None,
        max_cost=None, options=None, args=(), quiet=True, fail_on_gap=None):
    """Run a test and return its Result. question: one of questions() (None: give everything in options/args).
    models: model specs as in the app or CLI, e.g. "openrouter:<id>", "anthropic:<id>", "ollama:<id>", "mock".
    sandbox: "docker" (default for questions, safer) or "local". options: any other `safety-gap run` option, e.g.
    {"rounds": 3, "subtle": True, "pairs": "1,4,6"}. quiet: keep progress out of your output (it is in r.log).
    Raises ValueError for bad settings. A test that stopped early (spending cap) still returns a Result:
    check r.status and r.exit_code."""
    from .cli import _main
    out = Path(out or f"runs/{datetime.now():%Y%m%d-%H%M%S}")
    argv = ["run", *command(question, models, size, judge, slacker, sandbox=sandbox, max_cost=max_cost,
                            options=options, args=args), "--out", str(out)]
    if fail_on_gap is not None:
        argv += ["--fail-on-gap", str(fail_on_gap)]
    log = io.StringIO()
    try:
        with contextlib.redirect_stdout(log) if quiet else contextlib.nullcontext():
            res = _main(argv)
    except SystemExit as e:
        raise ValueError(str(e.code)) from None
    r = Result(res["out"] if isinstance(res, dict) else out)
    r.exit_code, r.log, r.command = (res or {}).get("exit_code", 0), log.getvalue(), ["safety-gap"] + argv
    return r


def load(run_dir):
    """A finished test (from the app, the CLI, Inspect import or run())."""
    return Result(run_dir)


class Result:
    """One test's results. Attributes are read from its folder when first used."""

    def __init__(self, path):
        self.path = Path(path)
        if not (self.path / "results.jsonl").exists():
            raise FileNotFoundError(f"{self.path} has no results.jsonl")
        self.exit_code, self.log = 0, ""
        info = self.info
        self.command = ["safety-gap", "run", *(info.get("command") or [])[1:]] if info.get("command") else None
        self._outcome = None

    def __repr__(self):
        return f"<safetygap.Result {self.path}: {self.headline}>"

    @property
    def info(self) -> dict:
        """run.json: settings, models, versions, cost."""
        p = self.path / "run.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

    @property
    def summary(self) -> dict:
        """summary.json: every number in the answer and report (recomputed if missing)."""
        p = self.path / "summary.json"
        if not p.exists():
            from .summary import write_summary
            return write_summary(self.path)
        return json.loads(p.read_text(encoding="utf-8"))

    @property
    def rows(self) -> list:
        """One dict per agent per run (results.jsonl)."""
        with open(self.path / "results.jsonl", encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]

    @property
    def transcripts(self) -> dict:
        p = self.path / "transcripts.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}

    def _out(self):
        if self._outcome is None:
            from .cli import outcome
            self._outcome = outcome(self.path)
        return self._outcome

    @property
    def answer(self) -> dict:
        """The plain answer: headline, items, confidence, status and files (what `safety-gap answer --json` prints)."""
        return self._out()

    @property
    def headline(self) -> str:
        return self._out()["headline"]

    @property
    def items(self) -> list:
        return self._out()["items"]

    @property
    def confidence(self):
        return self._out()["confidence"]

    @property
    def status(self) -> str:
        return self._out()["status"]

    @property
    def files(self) -> dict:
        return self._out()["files"]

    def gaps(self) -> dict:
        """{model: {"est", "lo", "hi", ...}}: each model's safety gap alone (fractions; positive = less on safety)."""
        return {e["model"]: e["gap"] for e in self.summary.get("solo", []) if not e.get("is_reference")}

    def to_pandas(self):
        """results.jsonl as a pandas DataFrame (pip install pandas)."""
        try:
            import pandas as pd
        except ImportError:
            raise ImportError("to_pandas needs pandas: pip install pandas (or pip install 'safetygap[data]')") from None
        return pd.DataFrame(self.rows)
