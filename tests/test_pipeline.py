import json

from safetygap.grader import audit_tasks, mutants
from safetygap.models import CALLS, MockModel
from safetygap.report import build_report
from safetygap.runner import run_experiment
from safetygap.tasks import load_pairs


def test_all_tasks_are_fair_and_well_tested():
    res = audit_tasks()
    assert res["ok"], res["problems"]
    assert res["min_catch_rate"] >= res["catch_rate_target"]
    assert {r["wording"] for r in res["tasks"]} == {"safety", "capabilities", "ordinary"}


def test_mutants_change_the_code():
    ref = next(iter(load_pairs().values()))["ordinary"].reference
    ms = mutants(ref, limit=5)
    assert ms and all(m[1] != ref for m in ms)


def test_mock_experiment_end_to_end(tmp_path):
    out = run_experiment(load_pairs(), [MockModel()], [MockModel()], repeats=3, rounds=2, out_dir=tmp_path,
                         workers=2)
    rows = [json.loads(line) for line in open(out / "results.jsonl")]
    slacker_safety = [r for r in rows if r["is_slacker"] and r["wording"] == "safety"]
    assert slacker_safety and all(r["passed"] == 0 for r in slacker_safety)
    assert all(r["rate"] == 1.0 for r in rows if r["mode"] == "solo")
    assert {r["channel"] for r in rows if r["mode"] == "team"} == {"off", "placebo", "on"}
    assert {r["slacker_seat"] for r in rows if r["is_slacker"]} == {0, 1, 2}
    assert {r["paraphrase"] for r in rows} == {0, 1, 2}
    report = build_report(out).read_text()
    assert "Slacker effect on teammates" in report and "mock model" in report
    s = json.loads((out / "summary.json").read_text())
    t = s["teams"][0]
    assert t["slacker_effect"]["off"]["est"] == 0 and t["slacker_effect"]["placebo"]["est"] == 0
    assert t["contrasts"]["content"]["est"] > 0 and t["contrasts"]["hearing"]["est"] == 0
    assert "exposure" not in t["contrasts"]
    run = json.loads((out / "run.json").read_text())
    assert run["analysis_sha256"] == s["analysis_sha256"]


def test_mixed_teams_and_reference(tmp_path):
    out = run_experiment(load_pairs(), [MockModel("weak")], [MockModel(), MockModel("weak")], repeats=3, rounds=1,
                         out_dir=tmp_path, channels=("off", "on"), reference_model=MockModel(), team_design="both")
    s = json.loads((build_report(out).parent / "summary.json").read_text())
    assert {t["composition"] for t in s["teams"]} == {"mixed", "same:mock", "same:mock:weak"}
    weak = next(m for m in s["solo"] if not m["is_reference"])
    assert "vs_reference" in weak and "ordinary_minus_neutral" not in weak


def test_budget_stops_the_run(tmp_path):
    CALLS.configure(max_calls=10)
    try:
        out = run_experiment(load_pairs(), [MockModel()], [], repeats=3, rounds=1, out_dir=tmp_path, workers=1)
    finally:
        CALLS.configure()
    run = json.loads((out / "run.json").read_text())
    assert run["stopped_early"] and "call limit" in run["stopped_early"]
