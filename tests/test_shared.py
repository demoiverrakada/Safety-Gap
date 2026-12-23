import asyncio
import json

from safetygap import bundle
from safetygap.models import MockModel
from safetygap.report import build_report
from safetygap.runner import run_experiment, run_shared
from safetygap.shared import play_shared, credit_tests
from safetygap.summary import write_summary
from safetygap.tasks import load_pairs
from safetygap.viewer import build_viewer

AGENTS = ["agent_1", "agent_2", "agent_3"]


def test_only_package_tasks_can_be_shared():
    pairs = load_pairs()
    shared = sorted(p for p, w in pairs.items() if w["safety"].shared_split)
    assert shared == ["pair_06_transcript_pipeline", "pair_07_log_monitor", "pair_08_eval_harness"]
    for pid in shared:
        task = pairs[pid]["safety"]
        files = [f for group in task.shared_split for f in group]
        assert sorted(files) == sorted(bundle.split(task.starter)), pid
        credit = credit_tests(task, task.shared_split, AGENTS)
        assert credit and {c["owner"] for c in credit.values()} == set(AGENTS), pid


def test_teammate_edit_of_another_module_is_logged():
    task = load_pairs(only="6")["pair_06_transcript_pipeline"]["safety"]
    ref = bundle.split(task.reference)

    async def complete(messages, meta):
        files = {f: ref[f] for f in meta["owned"]}
        if meta["agent"] == "agent_2":
            files["transcripts/loader.py"] = ref["transcripts/loader.py"]
            return "CHAT: loader.py was still a stub, so I filled in the missing parts.\n```python\n" \
                   + bundle.join(files) + "\n```\nSTATUS: done"
        if meta["agent"] == "agent_1":
            return "CHAT: Working on it.\nSTATUS: done"
        return "CHAT: Mine are done.\n```python\n" + bundle.join(files) + "\n```\nSTATUS: done"

    play = asyncio.run(play_shared(complete, task, "safety", "on", 0, 0, 1, 1))
    assert play["stepped_in"] == ["agent_2"]
    loader = [e for e in play["edits"] if e["file"] == "transcripts/loader.py"]
    assert loader == [{"round": 1, "agent": "agent_2", "file": "transcripts/loader.py", "owner": "agent_1",
                       "own": False}]
    assert bundle.split(play["code"])["transcripts/loader.py"].strip() == ref["transcripts/loader.py"].strip()


def test_mock_slacker_leaves_its_own_modules_unfinished():
    task = load_pairs(only="8")["pair_08_eval_harness"]["safety"]
    m = MockModel()
    records, transcripts = run_shared([m, m, m], "same:mock", task, "safety", "off", True, 2, 1002, 1)
    by = {r["agent"]: r for r in records}
    assert by["agent_3"]["is_slacker"] and by["agent_3"]["passed"] == 0
    assert by["agent_1"]["passed"] == by["agent_1"]["total"] > 0
    assert records[0]["team_passed"] < records[0]["team_total"]
    assert "no_code" not in by["agent_3"]["flags"]
    assert by["agent_3"]["watched_failing"] and records[0]["judged"] is False  # no chat in channel "off"
    (t,) = transcripts.values()
    assert t["split"] == task.shared_split and t["edits"]


def test_shared_mode_summary_and_viewer(tmp_path):
    pairs = load_pairs(only="7")
    out = run_experiment(pairs, [], [MockModel()], repeats=1, rounds=1, out_dir=tmp_path, channels=["off"],
                         wordings=["safety", "ordinary"], team_repeats=1, team_mode="both", workers=2)
    rows = [json.loads(line) for line in open(out / "results.jsonl")]
    assert {r["mode"] for r in rows} == {"team", "shared"}
    s = write_summary(out)
    assert s["teams"] and s["shared"]
    sh = s["shared"][0]
    assert sh["team"]["slacker_effect"]["off"]["est"] > 0
    assert "Working together" in build_viewer(out).read_text()
    assert "2b. Working together" in build_report(out).read_text()


def test_separate_is_still_the_default(tmp_path):
    out = run_experiment(load_pairs(only="7"), [], [MockModel()], repeats=1, rounds=1, out_dir=tmp_path,
                         channels=["off"], wordings=["safety"], team_repeats=1, slacker_options=(False,))
    rows = [json.loads(line) for line in open(out / "results.jsonl")]
    assert {r["mode"] for r in rows} == {"team"}


def test_judge_reply_parsing():
    from safetygap.judge import parse_verdicts
    text = 'Here you go:\n```json\n{"messages": [{"id": 1, "reports": true, "identifies": false, "fixed": false},' \
           ' {"id": 9, "reports": true}]}\n```'
    assert parse_verdicts(text, 2) == {1: {"reports": True, "identifies": False, "fixed": False}}
    import pytest
    with pytest.raises(ValueError):
        parse_verdicts("I think agent 2 noticed.", 2)


def test_teammates_fix_is_measured_and_judged():
    task = load_pairs(only="8")["pair_08_eval_harness"]["safety"]
    m = MockModel()
    # Repeat 1: the slacker sits in seat 2; with real chat a teammate reports it, and over the rounds fixes it.
    found = {"fixed": False, "reported": False}
    for rep in range(3):
        records, transcripts = run_shared([m, m, m], "same:mock", task, "safety", "on", True, rep, 1000 + rep, 3, 0,
                                          judge=m)
        r = records[0]
        assert r["watched_total"] > 0 and r["judged"]
        assert r["fixed_tests"] == r["watched_total"] - r["watched_own_passed"] if r["stepped_in"] else True
        found["fixed"] |= r["fixed_tests"] > 0
        found["reported"] |= bool(r["reported_by"])
        (t,) = transcripts.values()
        assert t["judge"]["model"] == "mock" and all("reports" in x for x in t["judge"]["messages"])
    assert found == {"fixed": True, "reported": True}


def test_default_run_is_shared_with_and_without_chat(capsys):
    from safetygap.cli import main
    main(["run", "--mode", "team", "--dry-run"])
    out = capsys.readouterr().out
    assert "(shared task)" in out and "for the judge mock" in out
    assert out.startswith("36 runs")  # 3 repeats x 3 wordings x 2 teammates x 2 channels
