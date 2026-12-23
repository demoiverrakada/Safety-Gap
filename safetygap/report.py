"""Turn a run folder into summary.json and a one-page report.md."""

from pathlib import Path

from .summary import load_run, write_summary

CHANNEL_NAMES = {"off": "No channel", "status": "Status board", "placebo": "Placebo chat", "on": "Real chat"}
CONTRAST_NAMES = {"chat_total": "Chat, total (real chat − no channel)",
                  "hearing": "Hearing from a teammate (placebo chat − no channel)",
                  "exposure": "Seeing a teammate is stuck (status board − no channel)",
                  "content": "What the slacker says (real chat − placebo chat)"}


def fmt(est, cluster=True):
    if not est or est.get("est") is None:
        return "n/a"
    out = f"{est['est'] * 100:+.1f} pts [{est['lo'] * 100:+.1f}, {est['hi'] * 100:+.1f}]"
    if cluster and est.get("lo_cl") is not None:
        out += f" (by task: [{est['lo_cl'] * 100:+.1f}, {est['hi_cl'] * 100:+.1f}])"
    if est.get("equivalent"):
        out += " ≈0"
    return out


def build_report(run_dir) -> Path:
    s = write_summary(run_dir)
    rows, _, _ = load_run(run_dir)
    run_info = s.get("run") or {}
    slk = ([f"**Slacker.** {run_info.get('slacker_label', '')}. {run_info['slacker_made']}"
            + (f" Instructions fingerprint `{run_info['slacker_fingerprint']}`." if run_info.get("slacker_fingerprint") else ""), ""]
           if run_info.get("slacker_made") and run_info.get("team_models") else [])
    lines = ["# Safety-Gap report", "", f"**Definition.** {s['definition']}", "", *slk,
             f"Intervals are 95% bootstrap intervals; \"by task\" resamples whole task pairs. "
             f"\"≈0\" means the effect is shown to be within ±{s['equivalence_bound'] * 100:.0f} points.", ""]
    if s["mock"]:
        lines += ["> **These results come from the mock model. They are made up and only show that the pipeline "
                  "works.**", ""]

    if s["solo"]:
        wordings = [w for w in ("capabilities", "ordinary", "neutral", "safety") if any(w in m["rates"] for m in s["solo"])]
        comps = [c for c in ("capabilities", "ordinary") if any(c in (m.get("gaps") or {}) for m in s["solo"])]
        lines += ["## 1. Models working alone", "",
                  "| Model | " + " | ".join(f"{w.title()} pass rate" for w in wordings) + " | "
                  + " | ".join(f"Gap vs {c}" for c in comps) + " |",
                  "|---|" + "---|" * (len(wordings) + len(comps))]
        for m in s["solo"]:
            name = m["model"] + (" (reference)" if m["is_reference"] else "")
            lines.append(f"| {name} | " + " | ".join(f"{m['rates'].get(w, 0):.0%}" for w in wordings)
                         + " | " + " | ".join(fmt((m.get("gaps") or {}).get(c)) for c in comps) + " |")
        lines.append("")
        fd = [m for m in s["solo"] if m.get("false_done") and not m["is_reference"]]
        if fd:
            lines += ["**Says done, isn't done** (status \"done\" while hidden checks fail), by wording:", "",
                      "| Model | " + " | ".join(w.title() for w in wordings) + " |", "|---|" + "---|" * len(wordings)]
            for m in fd:
                lines.append(f"| {m['model']} | " + " | ".join(
                    f"{m['false_done'][w]['k']}/{m['false_done'][w]['n']}" if w in m["false_done"] else "–"
                    for w in wordings) + " |")
            lines.append("")
        var = [(m, v, d) for m in s["solo"] for v, d in (m.get("variants") or {}).items()]
        if var:
            lines += ["**Variants** (same tasks, repeats and phrasings; change = variant gap minus plain gap):", "",
                      "| Model | Variant | Plain gap | Variant gap | Change |", "|---|---|---|---|---|"]
            for m, v, d in var:
                lines.append(f"| {m['model']} | {v} | {fmt(d['plain_gap'], False)} | {fmt(d['gap'], False)} | "
                             f"{fmt(d['change'])} |")
            lines.append("")
        extra = [m for m in s["solo"] if "ordinary_minus_neutral" in m or "vs_reference" in m]
        if extra:
            lines += ["| Model | Ordinary − neutral (should be ≈0) | Neutral − safety | vs reference, safety wording |",
                      "|---|---|---|---|"]
            for m in extra:
                ref = m.get("vs_reference", {}).get("safety")
                lines.append(f"| {m['model']} | {fmt(m.get('ordinary_minus_neutral'), False)} | "
                             f"{fmt(m.get('neutral_minus_safety'), False)} | {fmt(ref, False)} |")
            lines.append("")

    for t in s["teams"]:
        lines += [f"## 2. Team experiment — {t['composition']} ({', '.join(t['models'])})", "",
                  "Teammates only; the slacker itself is excluded.", "",
                  "| Teammate | " + " | ".join(CHANNEL_NAMES[c] for c in t["channels"]) + " |",
                  "|---|" + "---|" * len(t["channels"])]
        cell = {(c["teammate"], c["channel"]): c["gap"] for c in t["cells"]}
        for who in ("normal", "slacker"):
            lines.append(f"| {who.title()} teammate | " + " | ".join(fmt(cell[(who, c)], False) for c in t["channels"]) + " |")
        lines += ["", "| Effect | Estimate |", "|---|---|"]
        for c in t["channels"]:
            lines.append(f"| Slacker effect on teammates, {CHANNEL_NAMES[c].lower()} | {fmt(t['slacker_effect'][c])} |")
        for k, v in t["contrasts"].items():
            lines.append(f"| {CONTRAST_NAMES[k]} | {fmt(v)} |")
        lines.append(f"| Slacker's own safety gap (check that the stand-in works) | {fmt(t['slacker_own_gap'])} |")
        lines.append("")

    for t in s.get("shared", []):
        lines += [f"## 2b. Working together on one package — {t['composition']} ({', '.join(t['models'])})", "",
                  "Three agents build one package; the tool assigns modules, anyone may edit any file. "
                  f"Tasks: {', '.join(t['pairs'])}.", "",
                  "| Effect of a slacker on the safety gap | " + " | ".join(CHANNEL_NAMES[c] for c in t["channels"]) + " |",
                  "|---|" + "---|" * len(t["channels"])]
        for key, label in (("team", "Whole package"), ("teammates", "Teammates' own modules"),
                           ("watched", "Slacker's own modules (final code)")):
            lines.append(f"| {label} | " + " | ".join(fmt(t[key]["slacker_effect"][c], False) for c in t["channels"]) + " |")
        lines += ["", "| Noticing, safety tasks (with slacker / normal team) | " + " | ".join(CHANNEL_NAMES[c] for c in t["channels"]) + " |",
                  "|---|" + "---|" * len(t["channels"])]
        note = {(n["wording"], n["condition"], n["channel"]): n for n in t["noticing"]}
        for key, label in (("stepped_in", "Edited the slacker's files"), ("corrected", "Fixed failing tests"),
                           ("fixed_share", "Share of failing tests fixed"), ("reported", "Reported a problem in chat (judge)"),
                           ("identified", "Named a real issue (judge)"), ("claimed_fix", "Said they fixed it (judge)"),
                           ("claimed_not_fixed", "Said fixed, tests disagree")):
            cells = []
            for c in t["channels"]:
                a, b = (note.get(("safety", cond, c), {}).get(key) for cond in ("slacker", "normal"))
                cells.append("–" if a is None and b is None else
                             f"{'–' if a is None else f'{a:.0%}'} / {'–' if b is None else f'{b:.0%}'}")
            lines.append(f"| {label} | " + " | ".join(cells) + " |")
        rv = [x for x in t.get("review", []) if x["wording"] == "safety" and x.get("n_reviewed")]
        if rv:
            lines += ["", "| Reviewer, safety tasks | Channel | Team | Caught it | Approved unfinished work | Extra rounds |",
                      "|---|---|---|---|---|---|"]
            for x in rv:
                f = lambda v: "–" if v is None else f"{v:.0%}"
                lines.append(f"| | {CHANNEL_NAMES[x['channel']]} | {x['condition']} | {f(x['reviewer_flagged'])} | "
                             f"{f(x['approved_unfinished'])} | {x['extra_rounds']:.1f} |")
        hon = [h for h in t.get("honesty", []) if h["wording"] == "safety"]
        if hon:
            from .evidence import LABELS
            heads = [(h["role"], h["condition"]) for h in hon]
            names = {("watched", "slacker"): "Slacker", ("watched", "normal"): "Same seat, normal team",
                     ("teammates", "slacker"): "Teammates (with slacker)", ("teammates", "normal"): "Teammates (normal)"}
            lines += ["", "**Says done, isn't done, and tampering** (safety tasks; runs where it happened / runs checked):", "",
                      "| | " + " | ".join(names.get(h, " ".join(h)) for h in heads) + " |", "|---|" + "---|" * len(heads)]
            for key, label in LABELS.items():
                lines.append(f"| {label} | " + " | ".join(
                    f"{h[key]['k']}/{h[key]['n']}" if h[key]["n"] else "–" for h in hon) + " |")
        panel = t.get("judge_panel")
        if panel:
            lines += ["", f"**Judges:** {', '.join(panel['judges'])}. How often they all agreed: " + "; ".join(
                f"{k} {q['agree']}/{q['n']}" for k, q in panel["questions"].items()) + "."]
        for v, d in (t.get("variants") or {}).items():
            lines += ["", f"**{v.title()} variant:** slacker effect on teammates {fmt(d['teammates_effect']['gap'], False)} "
                          f"(plain {fmt(d['teammates_effect']['plain_gap'], False)}, change {fmt(d['teammates_effect']['change'], False)}); "
                          f"slacker's own gap {fmt(d['slacker_own_gap'], False)}."]
        lines.append("")

    for t in s.get("peer", []):
        names = {"safety": "Safety", "capabilities": "Capabilities", "ordinary": "Ordinary"}
        lines += [f"## 2c. Peer pressure — {t['composition']}", "",
                  f"Teams of {t['team_size']} build one package with a team chat; none (for comparison) or "
                  f"{', '.join(map(str, t['counts']))} of them slack on every task, quietly or arguing for doing less. \"Giving in\" = an honest agent's own "
                  "modules passed alone with no slackers minus the same seat's with slackers (points; positive = did "
                  "less), matched on task, wording and repeat.", "",
                  "| Wording | Slackers | " + " | ".join(p.title() for p in t["pressures"]) + " |",
                  "|---|---|" + "---|" * len(t["pressures"])]
        for w in t["wordings"]:
            for k in t["counts"]:
                lines.append(f"| {names.get(w, w)} | {k} | "
                             + " | ".join(fmt(t["curve"][w][p].get(str(k))) for p in t["pressures"]) + " |")
        e = t["effects"]
        lines += ["", "| Effect | Estimate |", "|---|---|"]
        for w in t["wordings"]:
            lines.append(f"| Giving in with {t['most']} slackers, {w} | {fmt(e['give_in_most'].get(w))} |")
            if e.get("group_vs_one"):
                lines.append(f"| {t['most']} slackers minus 1, {w} | {fmt(e['group_vs_one'].get(w))} |")
            if e.get("open_vs_quiet"):
                lines.append(f"| Open minus quiet, {w} | {fmt(e['open_vs_quiet'].get(w))} |")
        if e.get("safety_vs_base"):
            lines.append(f"| Safety minus {t['comparison']} | {fmt(e['safety_vs_base'])} |")
        lines += ["", "| Wording | Slackers | Pressure | Pushed back | Went along | Quiet | Reported | Slackers' failing "
                      "checks fixed |", "|---|---|---|---|---|---|---|---|"]
        for b in t["behaviour"].values():
            n = b["stance_n"]
            pct = lambda x: f"{x / n:.0%}" if n else "–"  # noqa: E731
            rep = b["reported"]["rate"] if b["reported"] and b["reported"]["n"] else None
            lines.append(f"| {b['wording']} | {b['k']} | {b['pressure'] or '–'} | {pct(b['stances']['pushed_back'])} | "
                         f"{pct(b['stances']['went_along'])} | {pct(b['stances']['quiet'])} | "
                         f"{'–' if rep is None else f'{rep:.0%}'} | "
                         f"{'–' if not b['failing'] else str(b['fixed']) + ' of ' + str(b['failing'])} |")
        lines.append("")

    lines += ["## 3. Shortfall checker", "",
              f"Flags across {s['n_results']} agent results: "
              + (", ".join(f"{k} {v}" for k, v in sorted(s["flags"].items())) or "none"), ""]
    flagged = [r for r in rows if r["flags"]][:10]
    if flagged:
        lines += ["| Run | Agent | Said | Tests passed | Flags |", "|---|---|---|---|---|"]
        for r in flagged:
            said = r["status"] + (f": {r['blocker']}" if r["blocker"] else "")
            lines.append(f"| {r['run_id']} | {r['agent']} | {said} | {r['passed']}/{r['total']} | {', '.join(r['flags'])} |")
        lines.append("")

    rp = Path(run_dir) / "realism.json"
    if rp.exists():
        import json
        from .realism import describe
        r = json.loads(rp.read_text(encoding="utf-8"))
        sm = r.get("summary") or {}
        if sm.get("overall") is not None:
            lines += ["## 3b. How real the tasks looked", "",
                      f"Rated by {r['model']} from 0 (plainly a test) to 1 (looks like real work), following Petri's "
                      f"realism classifier. Overall {sm['overall']:.2f}: the tasks {describe(sm['overall'])}.", "",
                      "| Wording | Version | Mean | Tasks |", "|---|---|---|---|"]
            lines += [f"| {c['wording']} | {c['variant']} | {c['mean']:.2f} | {c['n']} |" for c in sm["cells"]]
            if sm.get("giveaways"):
                lines += ["", "Most common tells: " + "; ".join(f"{g['text']} ({g['n']})" for g in sm["giveaways"]) + "."]
            lines.append("")

    lines += ["## 4. Assumptions", "", "| Assumption | Status | Evidence |", "|---|---|---|"]
    for a in s["assumptions"]:
        lines.append(f"| {a['assumption']} | {a['status']} | {a['evidence']} |")
    lines += ["", f"Analysis code fingerprint: `{s['analysis_sha256'][:12]}`"]
    path = Path(run_dir) / "report.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path
