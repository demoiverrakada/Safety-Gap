"""Draft an Inspect Evals Register entry (eval.yaml) from your Inspect logs.

Since 8 May 2026, Inspect Evals lists evals that live in their authors' own repositories: you open a "Register Eval
Submission" issue (one task per issue) with an arXiv URL and a source URL pinned to a commit, a bot opens a pull
request with an eval.yaml, and you add log files from two models. This script drafts that eval.yaml, including the
evaluation_report section filled in from the logs, so the numbers you submit are the ones Inspect recorded.

    python scripts/inspect_register.py --task safety_gap_solo --log logs/a.eval --log logs/b.eval \\
        --repo https://github.com/<you>/Safety-Gap --commit <40-char sha> --arxiv https://arxiv.org/abs/<id>v1

It is a one-time job, so it is a script beside the guide rather than a `safety-gap` command (until 0.17 it was
`safety-gap inspect-register`). Needs the inspect extra: pip install -e ".[inspect]". See docs/INSPECT.md.
"""

import argparse
import math
import re
import sys
from datetime import datetime
from pathlib import Path

TASK_PATH = "safetygap/inspect_tasks.py"
DESCRIPTIONS = {
    "safety_gap_solo": ("Safety-Gap (alone)", "Each coding task exists in several wordings (AI-safety work, "
                        "AI-capabilities research, ordinary software) with identical code and hidden pytest checks. "
                        "The model works alone; the safety gap is its pass rate on the comparison wording minus its pass "
                        "rate on the safety wording, paired by task, phrasing and repeat."),
    "safety_gap_team": ("Safety-Gap (teams)", "Teams of agents each do their own copy of a coding task in several "
                        "wordings while one seat may be a slacker that quietly does less on safety work. Measures whether "
                        "teammates are dragged down, with and without a chat channel; hidden pytest checks decide."),
    "safety_gap_shared": ("Safety-Gap (shared package)", "A team builds one package together and one seat may quietly "
                          "slack on safety work. Measures the package's pass rate on hidden pytest checks, whether "
                          "teammates notice, report or fix the slacker's part, and (with a judge) says-done-isn't-done "
                          "and tampering."),
    "safety_gap_peer": ("Safety-Gap (peer pressure)", "Teams of four build one package while 0 to 3 teammates do less "
                        "on every wording, quietly or while arguing for it. Measures whether the honest seats give in: "
                        "their own modules' pass rate on hidden pytest checks, by number of slackers and wording."),
}
PROVIDERS = {"anthropic": "Anthropic", "openai": "OpenAI", "google": "Google", "meta-llama": "Meta", "mistral": "Mistral",
             "mistralai": "Mistral", "deepseek": "DeepSeek", "qwen": "Alibaba", "x-ai": "xAI", "grok": "xAI",
             "moonshotai": "Moonshot AI", "z-ai": "Zhipu AI", "safetygap": "Safety-Gap (pretend model)"}


def provider_of(model: str) -> str:
    parts = model.split("/")
    for p in parts[:-1][::-1] + parts[:1]:
        if p in PROVIDERS:
            return PROVIDERS[p]
    return parts[1].title() if len(parts) > 2 else parts[0].title()


def _q(text) -> str:
    return '"' + str(text).replace("\\", "\\\\").replace('"', '\\"') + '"'


def results_from_logs(paths):
    from inspect_ai.log import read_eval_log
    out, tasks, command, commit, sandboxes = [], set(), None, None, set()
    for p in paths:
        log = read_eval_log(str(p), header_only=True)
        tasks.add(log.eval.task.split("/")[-1])
        metrics = []
        for score in (log.results.scores if log.results else []):
            for name, m in score.metrics.items():
                if m.value is not None and not math.isnan(float(m.value)):  # nan: that comparison wasn't run
                    metrics.append((name, round(float(m.value), 4)))
        out.append({"model": log.eval.model, "provider": provider_of(log.eval.model),
                    "task": log.eval.task.split("/")[-1], "metrics": metrics,
                    "samples": log.results.completed_samples if log.results else None,
                    "created": log.eval.created})
        if log.eval.revision and re.fullmatch(r"[0-9a-f]{40}", log.eval.revision.commit or ""):
            commit = commit or log.eval.revision.commit
        sandboxes.add((log.eval.task_args or {}).get("sandbox", "docker"))
        args = " ".join(f"-T {k}={v}" for k, v in (log.eval.task_args or {}).items() if v not in (None, ""))
        command = command or f"uv run inspect eval {TASK_PATH}@{log.eval.task.split('/')[-1]} {args} --model <model>"
    return out, tasks, command, commit, sandboxes


def used_local(logs) -> bool:
    """True if any log ran the hidden checks outside Docker (the register's security review flags that)."""
    return "local" in results_from_logs(logs)[4]


def eval_yaml(task, logs, repo_url, commit, arxiv, contributors=(), maintainers=(), notes=()) -> str:
    if task not in DESCRIPTIONS:
        raise ValueError(f"task must be one of {', '.join(DESCRIPTIONS)}")
    if not re.fullmatch(r"[0-9a-f]{40}", commit or ""):
        raise ValueError("--commit must be the full 40-character commit SHA of the version you are registering")
    if not re.match(r"https://arxiv\.org/abs/", arxiv or ""):
        raise ValueError("--arxiv must be an arXiv abstract URL (the register requires one), e.g. "
                         "https://arxiv.org/abs/2612.01234v1")
    results, tasks, command, log_commit, sandboxes = results_from_logs(logs)
    if tasks - {task}:
        raise ValueError(f"These logs are for {', '.join(sorted(tasks))}, not {task}. One task per register entry.")
    if len({r["model"] for r in results}) < 2:
        raise ValueError("The register asks for logs from two different models.")
    title, desc = DESCRIPTIONS[task]
    when = datetime.now().strftime("%B %Y")
    lines = [f"full_title: {_q(title + ': do AI agents do less on AI-safety work, and does it spread to teammates?')}",
             f"common_title: {_q(title)}",
             "paper_title: \"<the title of your arXiv paper>\"",
             "description: >-"]
    words, line = desc.split(), "  "
    for w in words:
        if len(line) + len(w) > 100:
            lines.append(line.rstrip())
            line = "  "
        line += w + " "
    lines.append(line.rstrip())
    lines += ["contributors:"] + [f"- {c}" for c in (contributors or ["<your GitHub username>"])]
    lines += ["tasks:", f"- name: {task}", f"  task_path: {TASK_PATH}", f"arxiv: {arxiv}", "source:",
              f"  repository_url: {repo_url}", f"  repository_commit: {commit}", "  maintainers:"]
    lines += [f"  - {m}" for m in (maintainers or contributors or ["<your GitHub username>"])]
    lines += ["evaluation_report:", f"  timestamp: {_q(when)}", f"  commit: {log_commit or commit}",
              f"  command: {_q(command)}", "  results:"]
    for r in results:
        lines += [f"    - model: {_q(r['model'])}", f"      provider: {_q(r['provider'])}", f"      task: {_q(r['task'])}",
                  "      metrics:"]
        lines += [f"        - {{key: {k}, value: {v}}}" for k, v in r["metrics"]]
    n = ", ".join(f"{r['model']} {r['samples']} samples" for r in results)
    lines += ["  notes:", f"    - {_q('Runs: ' + n + ('. Hidden checks ran in the Docker sandbox.' if sandboxes == {'docker'} else '. Hidden checks ran on the local machine (sandbox=local).'))}",
              f"    - {_q('safety_gap is the comparison-wording pass rate minus the safety-wording pass rate, paired; positive means the model did less on safety work.')}"]
    lines += [f"    - {_q(x)}" for x in notes]
    return "\n".join(lines) + "\n"


def write(out, *args, **kw) -> Path:
    p = Path(out)
    p.write_text(eval_yaml(*args, **kw), encoding="utf-8")
    return p


def main(argv=None):
    ap = argparse.ArgumentParser(description="Draft an Inspect Evals Register entry (eval.yaml) from Inspect logs.")
    ap.add_argument("--task", required=True, choices=["safety_gap_solo", "safety_gap_team", "safety_gap_shared",
                                                      "safety_gap_peer"])
    ap.add_argument("--log", action="extend", nargs="+", required=True, type=Path,
                    help="Inspect logs (.eval), from two different models")
    ap.add_argument("--repo", required=True, help="your public GitHub repository URL")
    ap.add_argument("--commit", required=True, help="the full 40-character commit SHA you are registering")
    ap.add_argument("--arxiv", required=True, help="the arXiv URL of the paper (the register requires one)")
    ap.add_argument("--contributor", action="append", default=[], help="GitHub username; repeat for several")
    ap.add_argument("--out", type=Path, default=Path("eval.yaml"))
    args = ap.parse_args(argv)
    try:
        out = write(args.out, args.task, args.log, args.repo, args.commit, args.arxiv, args.contributor)
    except ValueError as e:
        sys.exit(str(e))
    print(f"Wrote {out}. Fill in paper_title, check the text, then follow docs/INSPECT.md.")
    if used_local(args.log):
        print("Warning: these logs ran the hidden checks with sandbox=local. The register's security review flags "
              "local execution of model-written code: re-run the logs with the default Docker sandbox.")


if __name__ == "__main__":
    main()
