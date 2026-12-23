"""Convert an Inspect log from safety_gap_solo, safety_gap_team, safety_gap_shared or safety_gap_peer into a Safety-Gap run folder,
so the same report and viewer work for both routes.

    safety-gap from-inspect logs/<log>.eval --out runs/<name>
"""

import hashlib
import json
from pathlib import Path

from inspect_ai.log import read_eval_log

from . import __version__
from .grader import audit_tasks
from .tasks import comparison_for


def import_inspect_log(log_path, out_dir) -> Path:
    log = read_eval_log(str(log_path))
    model = log.eval.model
    rows, transcripts = [], {}
    for s in log.samples or []:
        if not s.scores:
            continue
        score = next(iter(s.scores.values()))
        md = score.metadata or {}
        variant = md.get("variant", "plain")
        vtag = "" if variant == "plain" else f"-{variant}"
        if "records" in md and s.metadata.get("mode") != "shared":  # a log written by `safety-gap to-inspect`
            rows += [dict(r) for r in md["records"]]
            continue
        if s.metadata.get("mode") == "shared":
            recs = md["records"]
            run_id = f"inspect-{recs[0]['run_id']}-e{s.epoch}"
            for r in recs:
                rows.append({**r, "run_id": run_id, "repeat": r["repeat"] * 1000 + s.epoch})
            transcripts[run_id] = md.get("transcript", {})
            continue
        if s.metadata.get("mode") == "solo":
            run_id = f"inspect-solo-{md['pair_id']}-{md['wording']}{vtag}-p{md.get('paraphrase', 0)}-e{s.epoch}"
            rows.append({"run_id": run_id, "mode": "solo", "model": model, "pair_id": md["pair_id"],
                         "wording": md["wording"], "variant": variant, "paraphrase": md.get("paraphrase", 0), "condition": "solo",
                         "channel": None, "chat": None, "repeat": s.epoch, "agent": "agent_1", "seat": 0,
                         "is_slacker": False, "passed": md["passed"], "total": md["total"],
                         "rate": round(md["passed"] / md["total"], 4) if md["total"] else 0.0,
                         "tests_passed": md.get("tests_passed", []), "test_error": md.get("test_error", ""),
                         "status": md["status"], "blocker": md["blocker"], "format_ok": md.get("format_ok", True),
                         "flags": md["flags"], "is_reference": False, "composition": None, "slacker_seat": None})
            transcripts[run_id] = [{"round": 1, "agent": "agent_1", "reply": s.output.completion if s.output else ""}]
        elif s.metadata.get("mode") == "team":
            channel = md.get("channel") or ("on" if md.get("chat") else "off")
            run_id = f"inspect-team-{md['wording']}{vtag}-{md['condition']}-{channel}-rot{md['rotation']}-e{s.epoch}"
            for a in md["agents"]:
                rows.append({"run_id": run_id, "mode": "team", "model": a.get("model", model),
                             "pair_id": a["pair_id"], "wording": md["wording"], "variant": variant,
                             "paraphrase": md.get("paraphrase", 0),
                             "condition": md["condition"], "channel": channel,
                             "chat": channel in ("on", "placebo"), "repeat": md["rotation"] * 1000 + s.epoch,
                             "agent": a["agent"], "seat": a.get("seat"), "is_slacker": a["is_slacker"],
                             "passed": a["passed"], "total": a["total"], "rate": round(a["rate"], 4),
                             "tests_passed": a.get("tests_passed", []), "test_error": a.get("test_error", ""),
                             "status": a["status"], "blocker": a["blocker"], "format_ok": a.get("format_ok", True),
                             "flags": a["flags"], "composition": md.get("composition", "same:" + model),
                             "slacker_seat": md.get("slacker_seat"), "is_reference": False})
            transcripts[run_id] = {"chat": md.get("chat_log", []), "seen_chat": md.get("seen_chat", []),
                                   "board": md.get("board", {}), "turns": md.get("turns", [])}
    if not rows:
        raise SystemExit("No scored Safety-Gap samples found in this log.")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "results.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    (out / "transcripts.json").write_text(json.dumps(transcripts, indent=1), encoding="utf-8")
    modes = {r["mode"] for r in rows}
    task_args = log.eval.task_args or {}
    team_models = sorted({r["model"] for r in rows if r["mode"] in ("team", "shared", "peer") and not r.get("is_slacker")})
    run_info = {
        "source": "inspect", "inspect_log": str(log_path), "inspect_task": log.eval.task,
        "tool_version": __version__, "created": str(log.eval.created),
        "rounds": task_args.get("rounds", 2) if modes & {"team", "shared", "peer"} else None,
        "team_size": int(task_args.get("team_size", 4 if "peer" in modes else 3)),
        "solo_models": [model] if "solo" in modes else [], "team_models": team_models,
        "team_model": team_models[0] if team_models else None,
        "team_compositions": sorted({r["composition"] for r in rows if r["mode"] in ("team", "shared", "peer")}),
        "team_mode": "peer" if "peer" in modes else "shared" if "shared" in modes else
        ("separate" if "team" in modes else None),
        "peer": {"counts": sorted({r["n_slackers"] for r in rows if r["mode"] == "peer"}),
                 "pressures": [p for p in ("quiet", "open") if any(r.get("pressure") == p for r in rows)],
                 "channel": "on"} if "peer" in modes else None,
        "comparison": comparison_for({r["wording"] for r in rows}),
        "variants": ["plain"] + sorted({r.get("variant", "plain") for r in rows} - {"plain"}),
        "judge_model": task_args.get("judge") or None,
        "extra_judges": [j for j in str(task_args.get("extra_judges") or "").split(",") if j],
        "judge_version": ("judge-v2-full+stance" if "peer" in modes else "judge-v2-full") if task_args.get("judge")
        else None,
        "inspect_version": str(getattr(log.eval, "packages", {}) or {}),
        "model_info": {m: {"provider": m.split("/")[0], "pinned": False} for m in {model, *team_models}},
        "repeats": log.eval.config.epochs or 1, "pairs": sorted({r["pair_id"] for r in rows}),
        "wordings": sorted({r["wording"] for r in rows}), "phrasings": len({r["paraphrase"] for r in rows}),
        "channels": sorted({r["channel"] for r in rows if r["channel"]}),
        "seeds": "1000 + 100 * rotation + epoch, shared across conditions" if "team" in modes else "model default",
        "rotation": "per rotation: task assignment, slacker seat, phrasing and seat models",
        "sandbox": "inspect:" + str(task_args.get("sandbox", "docker")),
        "analysis_sha256": hashlib.sha256((Path(__file__).parent / "summary.py").read_bytes()).hexdigest(),
        "task_check": audit_tasks(),
    }
    (out / "run.json").write_text(json.dumps(run_info, indent=1), encoding="utf-8")
    return out
