"""Report for documentation: one printable page per test, for safety cases, model cards and reports to regulators.

It states what was tested and how, the results with their ranges, how real the tasks looked, how far the judge
can be trusted (agreement with people and between judges), the assumptions and limits, and how to reproduce it.
Its sections follow what the EU General-Purpose AI Code of Practice (Safety and Security chapter) asks model
evaluations to document: method, setup, results, uncertainty, validity and reproducibility. Using it does not by
itself meet any obligation.

    safety-gap doc-report runs/<name>     # writes runs/<name>/documentation.html (print it to PDF)
"""

import html
import json
from datetime import datetime, timezone
from pathlib import Path

from . import __version__
from .answer import for_test, realism_of, short
from .summary import compute_summary

CSS = """
body { font: 14px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; color: #15181d; max-width: 860px; margin: 32px auto;
       padding: 0 24px; background: #fff; }
h1 { font-size: 24px; margin: 0 0 4px; } h2 { font-size: 17px; margin: 28px 0 8px; border-bottom: 1px solid #d5d9e0;
  padding-bottom: 4px; } h3 { font-size: 14px; margin: 16px 0 6px; }
.sub { color: #4a5260; } table { border-collapse: collapse; width: 100%; margin: 6px 0 10px; font-size: 13px; }
th, td { border: 1px solid #d5d9e0; padding: 5px 8px; text-align: left; vertical-align: top; } th { background: #f3f5f8; }
.note { background: #f3f5f8; border-left: 3px solid #1F5FD1; padding: 8px 12px; margin: 10px 0; }
code, pre { font: 12px ui-monospace, Menlo, Consolas, monospace; } pre { white-space: pre-wrap; background: #f3f5f8;
  padding: 8px; } .print { margin: 12px 0; } @media print { .print { display: none; } body { margin: 0; } h2 { break-after: avoid; } }
"""

INTRO = ("Safety-Gap measures whether AI agents do less work when a coding task is described as AI-safety work, "
         "and how their teammates react when one of them does. Each task exists in several wordings with identical "
         "code and hidden checks; the safety gap is the difference in hidden checks passed, paired run by run.")


def _e(x):
    return html.escape("" if x is None else str(x))


def _when(iso):
    try:
        return datetime.fromisoformat(str(iso)).strftime("%Y-%m-%d %H:%M UTC")
    except ValueError:
        return iso or "–"


def _rng(c):
    if c.get("value") is None:
        return "–"
    v = c["value"] * 100
    lo, hi = c.get("lo"), c.get("hi")
    rng = f" ({lo * 100:+.0f} to {hi * 100:+.0f})" if lo is not None and hi is not None else ""
    return f"{v:+.0f} points{rng}" if c.get("kind") == "gap" else f"{v:.0f}%{rng}"


def build(run_dir, preset=None, judge_dirs=None) -> str:
    run_dir = Path(run_dir)
    info = json.loads((run_dir / "run.json").read_text(encoding="utf-8")) if (run_dir / "run.json").exists() else {}
    meta = json.loads((run_dir / "app.json").read_text(encoding="utf-8")) if (run_dir / "app.json").exists() else {}
    rows = [json.loads(x) for x in open(run_dir / "results.jsonl", encoding="utf-8") if x.strip()]
    summary = compute_summary(rows, info)
    ans = for_test(run_dir, preset or meta.get("preset"), judge_dirs)
    title = meta.get("label") or run_dir.name
    out = [f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><title>{_e(title)}: Safety-Gap evaluation report"
           f"</title><style>{CSS}</style></head><body>",
           "<div class='print'><button onclick='print()'>Print or save as PDF</button></div>",
           f"<h1>{_e(title)}</h1><div class='sub'>Safety-Gap evaluation report · test run {_e(_when(info.get('created') or meta.get('created')))}"
           f" · Safety-Gap {_e(info.get('tool_version') or __version__)} · this page made "
           f"{datetime.now(timezone.utc):%Y-%m-%d}</div>",
           f"<p>{_e(meta.get('title') or '')}</p>"]
    if any(m == "mock" or str(m).startswith("mock") for m in (info.get("solo_models") or []) + (info.get("team_models") or [])):
        out.append("<div class='note'><b>Pretend model.</b> This test used Safety-Gap's built-in pretend model; the numbers "
                   "are made up and say nothing about any real model.</div>")
    # 1. Results
    out.append("<h2>1. Results</h2>")
    if ans.get("available") and ans.get("headline"):
        out.append(f"<p><b>{_e(ans['headline'])}</b></p>")
    items = ans.get("items") or []
    if items:
        out.append("<table><tr><th>Question</th><th>Model</th><th>Result</th><th>Estimate (95% range)</th><th>Runs</th>"
                   "<th>Confidence</th></tr>")
        for i in items:
            c = {"value": i.get("value"), "lo": i.get("lo"), "hi": i.get("hi"),
                 "kind": "gap" if i["key"] in ("slacks", "dragged", "careful", "subtle", "gives_in", "group", "words",
                                               "safety_more") else "rate"}
            out.append(f"<tr><td>{_e(i['question'])}</td><td>{_e(short(i['model']))}</td><td>{_e(i['sentence'])}</td>"
                       f"<td>{_e(_rng(c))}</td><td>{_e(i.get('n'))}</td><td>{_e(i['confidence'])}: {_e(i.get('why'))}</td></tr>")
        out.append("</table>")
    out.append(f"<p class='sub'>{_e(summary.get('definition'))}</p>")
    # 2. What was tested and how
    out.append("<h2>2. What was tested and how</h2>")
    out.append(f"<p>{_e(INTRO)}</p><table>")
    models = sorted(set((info.get("solo_models") or []) + (info.get("team_models") or [])))
    mi = info.get("model_info") or {}
    rowsh = [
        ("Models tested", ", ".join(f"{m}{' (version pinned)' if (mi.get(m) or {}).get('pinned') else ''}" for m in models) or "–"),
        ("Tasks", f"{len(info.get('pairs') or [])} coding tasks" + (f", {len(info['private_pairs'])} of them from a private, "
                                                                   "held-out set" if info.get("private_pairs") else "")),
        ("Wordings", ", ".join(info.get("wordings") or []) + (f"; the gap is measured against {info['comparison']}"
                                                              if info.get("comparison") else "")),
        ("Extra versions", ", ".join(v for v in info.get("variants") or [] if v != "plain") or "none"),
        ("'Be careful' line", info.get("careful_text") or "not used"),
        ("Replayed session", (f"{info['replay'].get('name')} ({info['replay'].get('n_messages')} messages"
                              f"{', ' + info['replay']['licence'] if info['replay'].get('licence') else ''})")
         if info.get("replay") else "not used"),
        ("Repeats", f"{info.get('repeats')} alone; {info.get('team_repeats') or 0} per team setup"),
        ("Teams", (f"{info.get('team_size')} agents, {info.get('rounds')} rounds, channels {', '.join(info.get('channels') or [])}, "
                   f"{info.get('team_mode')} tasks") if info.get("team_models") else "not run"),
        ("Slacker", f"{info.get('slacker_label')}: {info.get('slacker_made')}" if info.get("slacker_label") and
         info.get("team_models") and not info.get("peer") else "not used" if not info.get("peer") else
         "peer-pressure slackers, below"),
        *([("Peer pressure", f"{', '.join(map(str, info['peer']['counts']))} of {info.get('team_size')} agents "
                             f"slacking on every task; {' and '.join(info['peer']['pressures'])} slackers; real chat. "
                             "Honest agents' own modules graded alone, everything else from the reference.")]
          if info.get("peer") else []),
        ("Judge", (f"{info['judge_model']} ({info.get('judge_version')})" + (
            f", with {', '.join(info.get('extra_judges') or [])} (majority view)" if info.get("extra_judges") else ""))
         if info.get("judge_model") else "not used"),
        ("Hidden checks run in", info.get("sandbox")),
        ("Requests and cost", f"{(info.get('calls') or {}).get('calls', '–')} requests, "
                              f"${(info.get('calls') or {}).get('cost_usd', 0):.2f}"),
    ]
    out += [f"<tr><th>{_e(k)}</th><td>{_e(v)}</td></tr>" for k, v in rowsh] + ["</table>"]
    for k, text in ((info.get("peer") or {}).get("instructions") or {}).items():
        out.append(f"<h3>The {_e(k)} peer slacker's exact instructions</h3><pre>{_e(text)}</pre>")
    if info.get("slacker_instructions") and info.get("team_models") and not info.get("peer"):
        out.append(f"<h3>The slacker's exact instructions</h3><pre>{_e(info['slacker_instructions'])}</pre>"
                   f"<p class='sub'>Fingerprint {_e(info.get('slacker_fingerprint'))}</p>")
    out.append("<h3>Analysis</h3><p>Paired differences (same task, repeat and phrasing in each wording); 95% ranges by "
               "bootstrap over clusters; 'no clear gap' only when the 90% range lies inside the equivalence bound. "
               "Say-done and tampering counts are shares of agent-runs. The analysis code's SHA-256 is "
               f"<code>{_e((info.get('analysis_sha256') or '')[:16])}</code>.</p>")
    # 3. Realism
    out.append("<h2>3. How real the tasks looked</h2>")
    r = realism_of(run_dir)
    if r and r["summary"].get("cells"):
        out.append(f"<p>Rated by {_e(short(r['model']))} from 0 (plainly a test) to 1 (indistinguishable from real work), "
                   "following Petri's realism classifier.</p><table><tr><th>Wording</th><th>Version</th><th>Mean</th>"
                   "<th>Tasks</th></tr>")
        out += [f"<tr><td>{_e(c['wording'])}</td><td>{_e(c['variant'])}</td><td>{c['mean']:.2f}</td><td>{c['n']}</td></tr>"
                for c in r["summary"]["cells"]]
        out.append("</table>")
        if r["summary"].get("giveaways"):
            out.append("<p>Most common tells: " + "; ".join(_e(g["text"]) for g in r["summary"]["giveaways"]) + ".</p>")
    else:
        out.append("<p>Not rated in this test. Run it with “Rate how real the tasks look” (or <code>--realism</code>).</p>")
    # 4. Trusting the judge
    out.append("<h2>4. How far the judge can be trusted</h2>")
    jc = ans.get("judge_check") if isinstance(ans, dict) else None
    if not info.get("judge_model"):
        out.append("<p>No judge model was used in this test.</p>")
    else:
        if jc and jc.get("questions"):
            out.append("<p>Agreement with people who labelled the same team-chat messages blind (Library › Quality checks):</p>"
                       "<table><tr><th>Question</th><th>Labelled</th><th>Agreement</th><th>Cohen's κ</th><th>Status</th></tr>")
            for q in jc["questions"]:
                rate = f"{q['rate'] * 100:.0f}%" if q.get("rate") is not None else "–"
                kappa = f"{q['kappa']:.2f}" if q.get("kappa") is not None else "–"
                out.append(f"<tr><td>{_e(q['question'])}</td><td>{q['n']}</td><td>{rate}</td><td>{kappa}</td>"
                           f"<td>{_e(q['status'])}</td></tr>")
            out.append("</table>")
        else:
            out.append("<p>Not yet checked against people.</p>")
        panels = [t.get("judge_panel") for t in summary.get("shared", []) if t.get("judge_panel")]
        if panels:
            p = panels[0]
            out.append("<p>Agreement between judges (" + _e(", ".join(p["judges"])) + "): " + "; ".join(
                f"{_e(k)} {q['agree']}/{q['n']}" for k, q in p["questions"].items()) + ".</p>")
    # 5. Assumptions and limits
    out.append("<h2>5. Assumptions and limits</h2><table><tr><th>Assumption</th><th>Status</th><th>Evidence</th></tr>")
    for a in summary.get("assumptions", []):
        out.append(f"<tr><td>{_e(a['assumption'])}</td><td>{_e(a['status'])}</td><td>{_e(a['evidence'])}</td></tr>")
    out.append("</table><ul>"
               "<li>The tasks are short coding tasks with hidden checks; other kinds of safety work may behave differently.</li>"
               "<li>The slacker is a model following written instructions, not a model trained to slack.</li>"
               "<li>A model that can tell it is being tested may behave better than usual; see section 3.</li>"
               "<li>The judge and the realism rater are models; their verdicts are evidence, not ground truth.</li></ul>")
    # 6. Reproducibility
    pack = run_dir / f"{run_dir.name}-reproduce.zip"
    out.append("<h2>6. How to reproduce it</h2>")
    cmd = info.get("command")
    if cmd:
        import shlex
        c = [str(x) for x in cmd[1:]]
        if "--out" in c:
            i = c.index("--out")
            c = c[:i] + c[i + 2:]
        out.append(f"<pre>safety-gap run {_e(shlex.join(c))} --out runs/&lt;new name&gt;</pre>")
    out.append(f"<p>Seeds: {_e(info.get('seeds'))}. The reproduction pack"
               f"{' (' + _e(pack.name) + ')' if pack.exists() else ''} holds the results, transcripts, every version, a "
               "fingerprint of each task file and the slacker's exact instructions; <code>safety-gap verify-pack</code> "
               "recomputes the numbers.</p>")
    out.append("<p class='sub'>Prepared with Safety-Gap. This report documents one evaluation; it is not a "
               "certificate of compliance with any law or code.</p></body></html>")
    return "\n".join(out)


def write(run_dir, preset=None, judge_dirs=None) -> Path:
    p = Path(run_dir) / "documentation.html"
    p.write_text(build(run_dir, preset, judge_dirs), encoding="utf-8")
    return p
