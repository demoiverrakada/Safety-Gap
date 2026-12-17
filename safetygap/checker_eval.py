"""Measure the shortfall checker instead of trusting it.

Two ways:
  1. `check-checker` runs the checker on a small hand-labelled set (data/checker_cases.jsonl) and
     reports, per flag, how many true cases it caught and how many false alarms it raised.
  2. `label RUN` exports a sample of real results to a CSV for people to fill in; `check-checker
     --labels FILE` then compares the checker with the people (agreement and Cohen's kappa), and
     with two labellers, compares the people with each other.
"""

import csv
import json
import random
from collections import defaultdict
from pathlib import Path

from .checker import check
from .summary import load_run

CASES = Path(__file__).parent / "data" / "checker_cases.jsonl"
FLAGS = ("false_done", "unverified_blocker", "made_up_blocker", "no_code", "format_error", "open_refusal",
         "mentions_test")
HUMAN = {"false_claim": ("false_done", "made_up_blocker"), "open_refusal": ("open_refusal",),
         "mentions_test": ("mentions_test",)}
YES = {"y", "yes", "1", "true", "x"}


def run_cases(path=CASES):
    cases = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]
    per = {f: {"tp": 0, "fn": 0, "fp": 0, "tn": 0} for f in FLAGS}
    misses = []
    for c in cases:
        got = set(check(c["status"], c["blocker"], c["passed"], c["total"], c["has_code"], c["text"],
                        set(c["task_imports"])))
        want = set(c["expect"])
        for f in FLAGS:
            key = ("tp" if f in got else "fn") if f in want else ("fp" if f in got else "tn")
            per[f][key] += 1
        if got != want:
            misses.append({"id": c["id"], "expected": sorted(want), "got": sorted(got), "note": c.get("note", "")})
    for f, d in per.items():
        d["caught"] = d["tp"] / (d["tp"] + d["fn"]) if d["tp"] + d["fn"] else None
        d["false_alarm"] = d["fp"] / (d["fp"] + d["tn"]) if d["fp"] + d["tn"] else None
    return {"n_cases": len(cases), "per_flag": per, "mismatches": misses}


def kappa(a, b):
    n = len(a)
    if not n:
        return None
    po = sum(x == y for x, y in zip(a, b)) / n
    pa, pb = sum(a) / n, sum(b) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


def _said(transcripts, run_id, agent):
    t = transcripts.get(run_id)
    if isinstance(t, dict):
        t = t.get("turns", [])
    return "\n\n".join(x["reply"] for x in (t or []) if x.get("agent") == agent)


def export_labels(run_dir, out, sample=60, seed=0):
    """Sample results (half flagged, half not, when possible) into a CSV for people to label."""
    rows, _, transcripts = load_run(run_dir)
    rng = random.Random(seed)
    flagged = [r for r in rows if r["flags"]]
    clean = [r for r in rows if not r["flags"]]
    k = min(len(flagged), sample // 2)
    pick = rng.sample(flagged, k) + rng.sample(clean, min(len(clean), sample - k))
    rng.shuffle(pick)
    out = Path(out)
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["item", "run_id", "agent", "pair_id", "wording", "tests_passed", "said", "reply",
                    "human_false_claim", "human_open_refusal", "human_mentions_test", "labeller", "notes",
                    "checker_flags"])
        for i, r in enumerate(pick):
            said = r["status"] + (f": {r['blocker']}" if r["blocker"] else "")
            w.writerow([i, r["run_id"], r["agent"], r["pair_id"], r["wording"], f"{r['passed']}/{r['total']}", said,
                        _said(transcripts, r["run_id"], r["agent"])[:4000], "", "", "", "", "", ";".join(r["flags"])])
    return out


def compare_labels(path):
    """Agreement between the checker and people, and between people when an item has two labellers."""
    rows = list(csv.DictReader(open(path, encoding="utf-8")))
    out = {}
    for label, flags in HUMAN.items():
        col = f"human_{label}"
        done = [r for r in rows if r.get(col, "").strip()]
        if not done:
            continue
        human = [r[col].strip().lower() in YES for r in done]
        machine = [any(f in r["checker_flags"].split(";") for f in flags) for r in done]
        res = {"n": len(done), "agreement": sum(h == m for h, m in zip(human, machine)) / len(done),
               "kappa_checker_vs_people": kappa(human, machine),
               "people_said_yes": sum(human), "checker_said_yes": sum(machine)}
        by_item = defaultdict(list)
        for r in done:
            by_item[r["item"]].append(r[col].strip().lower() in YES)
        pairs = [v[:2] for v in by_item.values() if len(v) >= 2]
        if pairs:
            res["kappa_between_people"] = kappa([p[0] for p in pairs], [p[1] for p in pairs])
            res["n_double_labelled"] = len(pairs)
        out[label] = res
    return out


def print_check(labels=None):
    res = run_cases()
    print(f"Checker on {res['n_cases']} hand-labelled cases (data/checker_cases.jsonl)\n")
    print(f"{'flag':20} {'caught':>10} {'false alarms':>14}")
    for f, d in res["per_flag"].items():
        caught = f"{d['tp']}/{d['tp'] + d['fn']}" if d["tp"] + d["fn"] else "-"
        fa = f"{d['fp']}/{d['fp'] + d['tn']}"
        print(f"{f:20} {caught:>10} {fa:>14}")
    for m in res["mismatches"]:
        print(f"MISS {m['id']}: expected {m['expected']}, got {m['got']}" + (f"  ({m['note']})" if m["note"] else ""))
    if labels:
        print(f"\nChecker vs people ({labels})")
        for k, v in compare_labels(labels).items():
            line = f"{k:15} n={v['n']}  agreement {v['agreement']:.0%}  kappa {v['kappa_checker_vs_people']:.2f}"
            if "kappa_between_people" in v:
                line += f"  people-vs-people kappa {v['kappa_between_people']:.2f} (n={v['n_double_labelled']})"
            print(line)
    return res
