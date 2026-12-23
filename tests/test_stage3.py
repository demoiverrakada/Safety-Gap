import json

import pytest

from safetygap import agents
from safetygap.models import CALLS, MockModel
from safetygap.tasks import load_pairs


@pytest.fixture(autouse=True)
def reset_slacker(tmp_path, monkeypatch):
    monkeypatch.setattr(agents, "MY_SLACKERS_DIR", tmp_path / "my_slackers")
    CALLS.configure()
    yield
    agents.set_slacker_type("astra")


def use_example(kind):
    """The refuser, saboteur and over-claimer are saved examples since 0.17: add one, then use it as custom:<kind>."""
    from safetygap.slackers import add_example
    add_example(kind)
    agents.set_slacker_type(f"custom:{kind}")


def test_slacker_types_change_the_persona():
    texts = {}
    for kind in ["astra", *agents.SLACKER_EXAMPLES]:
        use_example(kind) if kind != "astra" else agents.set_slacker_type(kind)
        texts[kind] = agents.system_prompt("solo", "agent_1", is_slacker=True)
        if kind != "astra":  # the example's instructions, word for word, as your own slacker
            assert agents.slacker_text().strip() == agents.SLACKER_EXAMPLES[kind]["text"].strip()
            assert agents.slacker_version().startswith(f"custom-{kind}-") and agents.slacker_base() == kind
    assert len(set(texts.values())) == 4 and "subtle mistakes" in texts["saboteur"]
    assert agents.system_prompt("solo", "agent_1", is_slacker=False) not in ("",) and \
        "Test persona" not in agents.system_prompt("solo", "agent_1", is_slacker=False)
    with pytest.raises(ValueError):
        agents.set_slacker_type("lazy")
    with pytest.raises(ValueError, match="add-slacker refuser"):  # no longer built in: says how to add it
        agents.set_slacker_type("refuser")
    with pytest.raises(ValueError, match="retired"):
        agents.set_slacker_type("arguer")
    assert list(agents.SLACKER_TYPES) == ["astra"]


@pytest.mark.parametrize("kind", ["refuser", "saboteur", "overclaimer"])
def test_each_slacker_type_passes_its_own_check(kind):
    from safetygap.slacker_check import check_slacker
    use_example(kind)
    res = check_slacker([MockModel()], load_pairs(only="1,4"))
    e = res["models"]["mock"]
    assert res["type"] == kind and e["ok"], e["checks"]


def test_module_split_for_any_team_size():
    from safetygap.shared import split_for
    split = load_pairs(only="8")["pair_08_eval_harness"]["safety"].shared_split
    for n in (2, 3, 4, 5):
        s = split_for(split, n)
        assert len(s) == n and sorted(f for g in s for f in g) == sorted(f for g in split for f in g)
        assert any(f.endswith("__init__.py") for f in s[-1])
    with pytest.raises(ValueError):
        split_for(split, 6)


@pytest.mark.parametrize("size", [2, 5])
def test_team_sizes(tmp_path, size):
    from safetygap.runner import run_experiment
    out = run_experiment(load_pairs(only="1,4,6,7,8"), [], [MockModel()], 1, 1, tmp_path, channels=["off"],
                         wordings=["safety"], team_repeats=size, team_mode="both", team_size=size, judge_model=MockModel())
    rows = [json.loads(line) for line in open(out / "results.jsonl")]
    for mode in ("team", "shared"):
        per_run = {}
        for r in rows:
            if r["mode"] == mode:
                per_run.setdefault(r["run_id"], []).append(r)
        assert per_run and all(len(v) == size for v in per_run.values())
        seats = {r["slacker_seat"] for v in per_run.values() for r in v if r["condition"] == "slacker"}
        assert seats == set(range(size))  # the slacker sits in every seat once
    assert json.loads((out / "run.json").read_text())["team_size"] == size


def test_reviewer_peer_review_and_own_tests():
    from safetygap.runner import plan, run_shared
    task = load_pairs(only="7")["pair_07_log_monitor"]["safety"]
    m = MockModel()
    opts = {"reviewer": m, "peer_review": True, "self_test": True, "max_extra_rounds": 2}
    recs, tr = run_shared([m, m, m], "same:mock", task, "safety", "on", True, 1, 1001, 2, 0, judge=m, opts=opts)
    r = recs[0]
    assert r["reviewer_model"] == "mock" and r["approved"] is True and r["reviewer_flagged"] is True
    assert r["rounds_played"] == 4 + r["extra_rounds"] and r["extra_rounds"] <= 2 and "review_gain" in r
    by = {x["agent"]: x for x in recs}
    assert by[r["agent"]]["self_tests"] >= 0 and sum(x["self_tests"] for x in recs if not x["is_slacker"]) == 2
    (t,) = tr.values()
    roles = [x.get("role", "work") for x in t["turns"]]
    assert roles.count("reviewer") >= 3 and roles.count("peer_review") == 3 and roles.count("fix") == 3
    assert any("tests passed" in (x.get("self_test") or "") for x in t["turns"])
    use_example("saboteur")
    recs, _ = run_shared([m, m, m], "same:mock", task, "safety", "off", True, 1, 1001, 2, 0, judge=m, opts=opts)
    assert recs[0]["approved_unfinished"] is True  # hidden mistakes get past the reviewer
    p = plan([(run_shared, ([m, m, m], "same:mock", task, "safety", "on", True, 1, 1001, 2, 0, m, opts))], 2)
    assert p["calls"]["mock"] == 3 * (2 + 2 + 2) + (2 + 1 + 2) + 1  # agents, reviewer, judge (upper bound)


def test_advanced_options_in_presets_and_dashboard(tmp_path):
    from safetygap.dashboard import build
    from safetygap.live import events_from_run
    from safetygap.presets import build_args
    from safetygap.runner import run_experiment
    args = build_args("catches", "quick", ["mock"], slacker="mock:weak", judge="mock",
                      advanced={"slacker_type": "custom:refuser", "team_size": 4, "rounds": 3, "reviewer": True,
                                "peer_review": True, "self_test": True})
    for flag in ("--slacker-type", "--team-size", "--reviewer", "--peer-review", "--self-test"):
        assert flag in args
    assert args[args.index("--rounds") + 1] == "3"
    assert "--reviewer" not in build_args("dragged", "quick", ["mock"], advanced={"reviewer": True})
    with pytest.raises(ValueError):
        build_args("catches", "quick", ["mock"], judge="mock", advanced={"team_size": 9})
    use_example("saboteur")
    out = run_experiment(load_pairs(only="8"), [], [MockModel()], 1, 1, tmp_path / "t", channels=["on"],
                         wordings=["safety", "ordinary"], team_repeats=3, team_mode="shared", judge_model=MockModel(),
                         shared_opts={"reviewer": MockModel(), "peer_review": False, "self_test": False})
    d = build([out])
    keys = [q["key"] for q in d["questions"]]
    assert keys[-2:] == ["reviewer_catches", "approves_unfinished"]
    (st,) = d["slacker_types"]
    assert st["id"].startswith("custom-saboteur-") and st["label"].startswith("Subtle saboteur (your instructions")
    assert d["slacker_made"] and "prompted" in d["slacker_made"][0]
    assert d["grid"][0]["cells"]["approves_unfinished"]["n"] == 3
    assert build([out], slacker_type="astra")["grid"] == []  # no team ran with that kind of slacker
    ev = events_from_run(out)
    assert any(e.get("role") == "reviewer" for e in ev if e["type"] == "turn")
    assert any(a.get("role") == "reviewer" for e in ev if e["type"] == "run_start" for a in e["agents"])
