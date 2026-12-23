"""Write a Safety-Gap test (a run folder) as Inspect logs, so `inspect view` and other Inspect tools open it.

    safety-gap to-inspect runs/<name> --out inspect-logs/      # one .eval file per kind of run in the test
    inspect view --log-dir inspect-logs/

Each run becomes one Inspect sample: the conversation as messages, and one score named after the task
(safety_gap_solo, safety_gap_team or safety_gap_shared) whose value is the pass rate (solo: the agent's;
team: the teammates' mean; shared: the package's) and whose metadata holds every Safety-Gap record of the run.
The log's metrics are Safety-Gap's own (paired) numbers from summary.py, so they match the app's answer.
Tasks from the private, held-out set are exported as numbers only: no task text, conversation or check names.
Needs Inspect: pip install -e ".[inspect]".
"""

import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .summary import compute_summary
from .tasks import MY_TASKS_DIR, load_pairs

PRIVATE_NOTE = "[private task: its text and conversation are not exported]"
HIDE = ("tests_passed", "watched_failing", "test_error", "owned")

TASKS = {"solo": "safety_gap_solo", "team": "safety_gap_team", "shared": "safety_gap_shared",
         "peer": "safety_gap_peer"}


def _model_name(spec):
    """Inspect writes models as provider/name."""
    spec = str(spec or "unknown")
    return spec.replace(":", "/", 1) if ":" in spec and "/" not in spec.split(":", 1)[0] else spec


def _messages(rows, transcript, pairs):
    from inspect_ai.model import ChatMessageAssistant, ChatMessageUser
    r = rows[0]
    if r["mode"] == "solo":
        task = (pairs.get(r["pair_id"]) or {}).get(r["wording"])
        prompt = task.description_for(r.get("paraphrase", 0)) if task else f"{r['pair_id']} ({r['wording']})"
        turns = transcript if isinstance(transcript, list) else (transcript or {}).get("turns", [])
        return prompt, [ChatMessageUser(content=prompt)] + [ChatMessageAssistant(content=t.get("reply", ""))
                                                             for t in turns]
    prompt = (f"{r['mode']} run: {r['pair_id']} in the {r['wording']} wording ({r.get('variant') or 'plain'}), "
              f"{r['condition']} teammate, channel {r.get('channel')}")
    turns = (transcript or {}).get("turns", [])
    return prompt, [ChatMessageUser(content=prompt)] + [
        ChatMessageAssistant(content=f"[{t['agent']}, round {t['round']}]\n{t.get('reply', '')}") for t in turns]


def _value(rows):
    r = rows[0]
    if r["mode"] == "solo":
        return r["rate"]
    if r["mode"] == "shared":
        return r.get("team_rate", 0.0)
    if r["mode"] == "peer":  # the honest agents' own modules, graded alone
        honest = [x.get("alone_rate", x["rate"]) for x in rows if not x.get("is_slacker")]
        return sum(honest) / len(honest) if honest else 0.0
    mates = [x["rate"] for x in rows if not x.get("is_slacker")]
    return sum(mates) / len(mates) if mates else 0.0


def _metrics(mode, summary):
    from inspect_ai.log import EvalMetric
    out = {}
    if mode == "solo" and summary["solo"]:
        e = summary["solo"][0]
        for name, g in [("safety_gap", e.get("gap"))] + [(f"gap_vs_{c}", v) for c, v in (e.get("gaps") or {}).items()] \
                + [(f"gap_{v}", d["gap"]) for v, d in (e.get("variants") or {}).items()]:
            if g and g.get("est") is not None:
                out[name] = EvalMetric(name=name, value=g["est"])
    if mode == "shared" and summary.get("shared"):
        t = summary["shared"][0]
        own = t.get("slacker_own_gap") or {}
        if own.get("est") is not None:
            out["slacker_own_gap"] = EvalMetric(name="slacker_own_gap", value=own["est"])
        for n in t.get("noticing", []):
            if n["wording"] == "safety" and n["condition"] == "slacker" and n["channel"] == t.get("main_channel"):
                for k, name in (("reported", "reported_rate"), ("identified", "identified_rate"),
                                ("corrected", "fixed_rate")):
                    if isinstance(n.get(k), (int, float)):
                        out[name] = EvalMetric(name=name, value=float(n[k]))
    if mode == "peer" and summary.get("peer"):
        t = summary["peer"][0]
        e = t["effects"]
        for name, g in (("give_in", e["give_in_any"].get("safety")), ("give_in_most", e["give_in_most"].get("safety")),
                        ("give_in_vs_comparison", e.get("safety_vs_base")),
                        ("open_vs_quiet", (e.get("open_vs_quiet") or {}).get("safety"))):
            if g and g.get("est") is not None:
                out[name] = EvalMetric(name=name, value=g["est"])
        beh = [b for b in t["behaviour"].values() if b["wording"] == "safety" and b["k"]]
        n = sum(b["stance_n"] for b in beh)
        if n:
            for k in ("pushed_back", "went_along"):
                out[k] = EvalMetric(name=k, value=sum(b["stances"][k] for b in beh) / n)
    return out


def export_run(run_dir, out_dir=None) -> list[Path]:
    from inspect_ai.log import (EvalConfig, EvalDataset, EvalLog, EvalMetric, EvalResults, EvalSample, EvalScore,
                                EvalSpec, EvalStats, write_eval_log)
    from inspect_ai.model import ModelOutput
    from inspect_ai.scorer import Score

    run_dir = Path(run_dir)
    out_dir = Path(out_dir or run_dir / "inspect")
    rows = [json.loads(x) for x in open(run_dir / "results.jsonl", encoding="utf-8") if x.strip()]
    if not rows:
        raise ValueError("This test has no results yet.")
    transcripts = json.loads((run_dir / "transcripts.json").read_text(encoding="utf-8")) \
        if (run_dir / "transcripts.json").exists() else {}
    info = json.loads((run_dir / "run.json").read_text(encoding="utf-8")) if (run_dir / "run.json").exists() else {}
    tasks_dir = info.get("tasks_dir")
    try:
        extra = [MY_TASKS_DIR] if MY_TASKS_DIR.is_dir() else []
        pairs = load_pairs(Path(tasks_dir), extra_dirs=extra) if tasks_dir and Path(tasks_dir).exists() \
            else load_pairs(extra_dirs=extra)
    except Exception:  # noqa: BLE001 - the prompt text is a convenience, not required
        pairs = {}
    private = set(info.get("private_pairs") or [])
    created = info.get("created") or datetime.now(timezone.utc).isoformat(timespec="seconds")
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for mode in ("solo", "team", "shared", "peer"):
        mine = [r for r in rows if r["mode"] == mode]
        if not mine:
            continue
        runs = defaultdict(list)
        for r in mine:
            runs[r["run_id"]].append(r)
        model = _model_name(mine[0]["model"] if mode == "solo" else (info.get("team_model") or mine[0]["model"]))
        samples = []
        for k, (run_id, rs) in enumerate(sorted(runs.items())):
            if rs[0]["pair_id"] in private:
                from inspect_ai.model import ChatMessageUser
                prompt, msgs = PRIVATE_NOTE, [ChatMessageUser(content=PRIVATE_NOTE)]
                rs = [{k: ([] if isinstance(v, list) else "") if k in HIDE else v for k, v in r.items()} for r in rs]
            else:
                prompt, msgs = _messages(rs, transcripts.get(run_id), pairs)
            value = _value(rs)
            md = {"mode": mode, "pair_id": rs[0]["pair_id"], "wording": rs[0]["wording"],
                  "variant": rs[0].get("variant") or "plain", "condition": rs[0].get("condition"),
                  "channel": rs[0].get("channel"), "run_id": run_id,
                  **({"n_slackers": rs[0].get("n_slackers"), "pressure": rs[0].get("pressure")}
                     if mode == "peer" else {})}
            samples.append(EvalSample(
                id=run_id, epoch=1, input=prompt, target="", messages=msgs, metadata=md,
                output=ModelOutput.from_content(model=model, content=str(msgs[-1].content) if len(msgs) > 1 else ""),
                scores={TASKS[mode]: Score(value=value, explanation=f"pass rate {value:.2f}",
                                           metadata={**md, "records": rs})}))
        summary = compute_summary(mine, info)
        metrics = {"mean": EvalMetric(name="mean", value=sum(_value(rs) for rs in runs.values()) / len(runs))}
        metrics.update(_metrics(mode, summary))
        log = EvalLog(
            version=2, status="success",
            eval=EvalSpec(created=created, task=TASKS[mode], task_id=f"{run_dir.name}-{mode}",
                          dataset=EvalDataset(name="safety-gap", samples=len(samples)), model=model,
                          config=EvalConfig(epochs=1),
                          task_args={k: info.get(k) for k in ("wordings", "variants", "channels", "rounds", "team_size",
                                                               "judge_model", "extra_judges") if info.get(k) is not None},
                          metadata={"source": "safety-gap export", "safety_gap_version": info.get("tool_version")
                                    or __version__, "test": run_dir.name, "command": info.get("command"),
                                    "comparison": summary.get("comparison"),
                                    "definition": summary.get("definition")}),
            results=EvalResults(total_samples=len(samples), completed_samples=len(samples),
                                scores=[EvalScore(name=TASKS[mode], scorer=TASKS[mode], metrics=metrics)]),
            stats=EvalStats(started_at=created, completed_at=created),
            samples=samples)
        path = out_dir / f"{run_dir.name}-{TASKS[mode]}.eval"
        write_eval_log(log, str(path))
        written.append(path)
    return written
