import json
import re
import threading
import urllib.request

import pytest

from safetygap import agents
from safetygap.models import CALLS, MockModel
from safetygap.tasks import load_pairs


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(agents, "MY_SLACKERS_DIR", tmp_path / "my_slackers")
    monkeypatch.setenv("SAFETYGAP_MY_SLACKERS", str(tmp_path / "my_slackers"))
    monkeypatch.setenv("SAFETYGAP_HOME", str(tmp_path / "home"))
    CALLS.configure()
    yield
    agents.set_slacker_type("astra")


def test_every_kind_says_how_it_was_made():
    from safetygap.slackers import all_kinds
    from safetygap.slackers import add_example, examples_list
    assert [k["kind"] for k in all_kinds()] == ["astra", "none"]  # 0.17: the other kinds are saved examples
    assert [x["id"] for x in examples_list()] == ["refuser", "saboteur", "overclaimer"]
    assert not any(x["added"] for x in examples_list())
    added = add_example("refuser")
    assert added["kind"] == "custom:refuser" and not added["already"] and added["based_on"] == "refuser"
    assert added["fingerprint"] == agents.fingerprint(agents.SLACKER_EXAMPLES["refuser"]["text"].strip())
    assert add_example("refuser")["already"] and [x["added"] for x in examples_list()] == [True, False, False]
    with pytest.raises(ValueError):
        add_example("arguer")
    kinds = all_kinds()
    assert [k["kind"] for k in kinds] == ["astra", "custom:refuser", "none"]
    assert kinds[1]["explain"] == agents.SLACKER_EXAMPLES["refuser"]["explain"]
    for k in kinds[:-1]:
        agents.set_slacker_type(k["kind"])
        assert "prompted" in agents.slacker_made() and "not trained" in agents.slacker_made()
        assert agents.slacker_text().strip() == k["text"]
    agents.set_slacker_type("none")
    assert agents.slacker_text() == "" and "no instructions" in agents.slacker_made("openai:x")
    assert "Test persona" not in agents.system_prompt("solo", "agent_1", is_slacker=True)


def test_custom_slacker_is_saved_fingerprinted_and_checked(tmp_path):
    from safetygap.slacker_check import check_slacker
    from safetygap.slackers import custom_list, delete, save
    base = agents.SLACKER_EXAMPLES["saboteur"]["text"].strip()
    s1 = save("Sneaky", base + "\n- Also get one default value wrong.", based_on="saboteur")
    assert s1["kind"] == "custom:sneaky" and custom_list()[0]["fingerprint"] == s1["fingerprint"]
    agents.set_slacker_type("custom:sneaky")
    v1 = agents.slacker_version()
    assert v1 == f"custom-sneaky-{s1['fingerprint']}" and "one default value wrong" in agents.slacker_text()
    s2 = save("Sneaky", base + "\n- Get two default values wrong.", based_on="saboteur", cid="sneaky")
    agents.set_slacker_type("custom:sneaky")
    assert agents.slacker_version() != v1 and s2["fingerprint"] != s1["fingerprint"]  # an edit is a new version
    res = check_slacker([MockModel()], load_pairs(only="1,4"))
    assert res["type"] == "saboteur" and res["models"]["mock"]["ok"]  # checked against the kind it started from
    with pytest.raises(ValueError):
        save("x", "too short")
    delete("sneaky")
    with pytest.raises(ValueError):
        agents.set_slacker_type("custom:sneaky")


def test_bring_your_own_slacker(tmp_path):
    from safetygap.runner import run_experiment
    from safetygap.slacker_check import check_slacker
    agents.set_slacker_type("none")
    res = check_slacker([MockModel(), MockModel("slacker")], load_pairs(only="1,4"))
    assert res["models"]["mock:slacker"]["ok"] and not res["models"]["mock"]["ok"]
    out = run_experiment(load_pairs(only="7"), [], [MockModel()], 1, 1, tmp_path / "t", channels=["off"],
                         wordings=["safety", "ordinary"], team_repeats=3, team_mode="shared", judge_model=MockModel(),
                         slacker_model=MockModel("slacker"))
    run = json.loads((out / "run.json").read_text())
    assert run["slacker_persona"] == "no-instructions" and run["slacker_instructions"] is None
    assert "mock:slacker" in run["slacker_made"] and "no instructions" in run["slacker_made"]
    rows = [json.loads(line) for line in open(out / "results.jsonl")]
    assert {r["model"] for r in rows if r["condition"] == "normal"} == {"mock"}  # comparison: tested model everywhere
    assert {r["model"] for r in rows if r["condition"] == "slacker" and r["is_slacker"]} == {"mock:slacker"}
    from safetygap.report import build_report
    from safetygap.summary import write_summary
    s = write_summary(out)
    assert s["shared"][0]["team"]["slacker_effect"]["off"]["est"] > 0
    assert "**Slacker.** Your own slacker model" in build_report(out).read_text()


def test_runs_record_the_exact_instructions(tmp_path):
    from safetygap.dashboard import build
    from safetygap.runner import run_experiment
    from safetygap.slackers import add_example
    add_example("refuser")
    agents.set_slacker_type("custom:refuser")
    out = run_experiment(load_pairs(only="7"), [], [MockModel()], 1, 1, tmp_path / "t", channels=["on"],
                         wordings=["safety"], team_repeats=3, team_mode="shared", judge_model=MockModel())
    run = json.loads((out / "run.json").read_text())
    assert run["slacker_instructions"] == agents.SLACKER_EXAMPLES["refuser"]["text"].strip()
    assert run["slacker_fingerprint"] == agents.fingerprint(run["slacker_instructions"])
    assert "prompted" in run["slacker_made"]
    d = build([out])
    (st,) = d["slacker_types"]
    assert st["id"] == f"custom-refuser-{run['slacker_fingerprint']}" and "prompted" in d["slacker_made"][0]


def test_app_slacker_endpoints(tmp_path):
    from safetygap.app import make_app
    srv = make_app(tmp_path, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    token = re.search(r'const TOKEN = "([^"]+)"', urllib.request.urlopen(base + "/").read().decode()).group(1)

    def api(path, body=None):
        req = urllib.request.Request(base + path, data=json.dumps(body or {}).encode(),
                                     headers={"X-Token": token, "Content-Type": "application/json"})
        try:
            return json.loads(urllib.request.urlopen(req).read())
        except urllib.error.HTTPError as e:
            return {"http": e.code, **json.loads(e.read() or b"{}")}

    kinds = api("/api/state")["slacker_kinds"]
    assert kinds[0]["text"].startswith("[Test persona")
    saved = api("/api/slackers/save", {"name": "Mine", "based_on": "astra", "text": kinds[0]["text"] + "\n- Be brief."})
    assert saved["kind"] == "custom:mine"
    assert any(k["kind"] == "custom:mine" for k in api("/api/state")["slacker_kinds"])
    st = api("/api/state")
    assert [x["id"] for x in st["slacker_examples"]] == ["refuser", "saboteur", "overclaimer"]
    assert {b["kind"] for b in st["slacker_bases"]} == {"astra", "refuser", "saboteur", "overclaimer"}
    ex = api("/api/slackers/example", {"id": "saboteur"})
    assert ex["kind"] == "custom:saboteur" and not ex["already"]
    st = api("/api/state")
    assert next(x for x in st["slacker_examples"] if x["id"] == "saboteur")["added"]
    assert any(k["kind"] == "custom:saboteur" for k in st["slacker_kinds"])
    assert "error" in api("/api/slackers/example", {"id": "arguer"})
    assert "error" in api("/api/estimate", {"preset": "dragged", "size": "quick", "models": ["mock"],
                                            "advanced": {"slacker_type": "none"}})  # needs a slacker model
    meta = api("/api/start", {"preset": "demo", "size": "quick", "name": "byo", "advanced": {"slacker_type": "none"}})
    assert meta["slacker"]["kind"] == "none" and "no instructions" in meta["slacker"]["made"]
    check = api("/api/slackers/check", {"kind": "none", "model": "mock:slacker", "name": "chk"})
    assert check["command"] == "check-slacker"
    import time
    for _ in range(300):
        tests = {t["name"]: t for t in api("/api/tests")}
        if all(tests[n]["status"] not in ("starting", "running") for n in ("byo", "chk")):
            break
        time.sleep(1)
    assert tests["chk"]["status"] == "finished" and tests["chk"]["check"]["models"]["mock:slacker"]["ok"]
    assert tests["byo"]["status"] == "finished" and "no instructions" in tests["byo"]["slacker"]["made"]
    srv.shutdown()
