"""0.14: notifications, renaming, and the routes into the wider evaluation world (Inspect, the register, Petri,
realism, private tasks, the report for documentation and reproduction packs)."""

import json
import shutil
import urllib.request
import zipfile
from pathlib import Path

import pytest

from safetygap.cli import main as cli
from test_redesign import home, server  # noqa: F401  (shared fixtures)


@pytest.fixture(scope="module")
def run_dir(tmp_path_factory):
    """One small finished test with the pretend model: solo, two tasks, two wordings, subtle, realism."""
    d = tmp_path_factory.mktemp("w") / "real"
    cli(["run", "--mode", "solo", "--pairs", "1,4", "--wordings", "safety,capabilities", "--subtle", "--realism",
         "--sandbox", "local", "--repeats", "1", "--out", str(d)])
    return d


# ---------------------------------------------------------------- notifications and renaming

def test_desktop_notification_commands_keep_text_out_of_the_command(monkeypatch):
    from safetygap import notify
    monkeypatch.setattr(notify.shutil, "which", lambda name: f"/bin/{name}")
    calls = []
    evil = "x'; rm -rf / #"
    assert notify.desktop(evil, "body", platform="win32", run=lambda cmd, **kw: calls.append((cmd, kw)))
    cmd, kw = calls[-1]
    assert evil not in " ".join(cmd) and kw["env"]["SG_TITLE"] == evil and "$env:SG_TITLE" in cmd[-1]
    assert notify.desktop(evil, "body", platform="darwin", run=lambda cmd, **kw: calls.append((cmd, kw)))
    assert evil not in " ".join(calls[-1][0]) and calls[-1][0][0] == "osascript"
    assert notify.desktop("t", "b", platform="linux", run=lambda cmd, **kw: calls.append((cmd, kw)))
    assert calls[-1][0][-2:] == ["t", "b"]  # notify-send takes arguments, not a shell line
    monkeypatch.setattr(notify.shutil, "which", lambda name: None)
    assert notify.desktop("t", "b", platform="linux", run=lambda *a, **k: 1 / 0) is False
    assert notify.message("My test", "finished") == ("Safety-Gap: My test", "Your answer is ready.")
    assert "paused" in notify.message("x", "paused")[1]


def test_ended_notifies_once_and_not_when_a_page_will(tmp_path):
    from safetygap.app import Tests
    t = Tests(tmp_path)
    shown = []
    t.notifier = lambda title, body: shown.append((title, body)) or True
    (tmp_path / "runs" / "a").mkdir(parents=True)
    meta = {"name": "a", "status": "finished", "notify": True, "label": "Gemma check"}
    assert t.ended("a", meta) and shown == [("Safety-Gap: Gemma check", "Your answer is ready.")]
    assert not t.ended("a", meta)  # once only
    assert not t.ended("a", {"name": "a", "status": "running", "notify": True})
    assert not t.ended("a", {"name": "a", "status": "finished"})  # not asked for
    import time
    t.browser_seen = time.time()  # an open page with permission shows it instead
    assert not t.ended("a", {"name": "a", "status": "finished", "notify": True}) and len(shown) == 1


def test_rename_and_notify_through_the_app(server):
    api, runs = server["api"], server["root"] / "runs"
    (runs / "t1").mkdir(parents=True)
    (runs / "t1" / "app.json").write_text(json.dumps({"name": "t1", "title": "x", "status": "finished", "preset": "slacks"}))
    r = api("/api/tests/rename", {"name": "t1", "label": "  Gemma   vs   Llama  "})
    assert "error" not in r
    listed = {t["name"]: t for t in api("/api/tests")}
    assert listed["t1"]["label"] == "Gemma vs Llama" and (runs / "t1").is_dir()
    api("/api/tests/rename", {"name": "t1", "label": ""})
    assert {t["name"]: t for t in api("/api/tests")}["t1"]["label"] == "t1"
    assert "error" in api("/api/tests/rename", {"name": "nope", "label": "x"})
    api("/api/tests/notify", {"name": "t1", "on": True})
    assert json.loads((runs / "t1" / "app.json").read_text())["notify"] is True
    page = server["page"]
    for words in ('id="rentest"', "Notify me when it's done", 'id="defnotify"', "new Notification("):
        assert words in page, words


# ---------------------------------------------------------------- realism

def test_realism_in_the_answer_report_and_plan(run_dir):
    from safetygap.answer import for_test
    r = json.loads((run_dir / "realism.json").read_text())
    cells = {(c["wording"], c["variant"]): c["mean"] for c in r["summary"]["cells"]}
    assert cells[("safety", "plain")] < cells[("capabilities", "plain")]  # the pretend rater's fixed scores
    assert ("safety", "subtle") in cells and r["summary"]["giveaways"]
    think = for_test(run_dir, "slacks")["cards"]["think"]
    assert think[0].startswith("How real the tasks looked") and "Common tells" in think[0]
    assert "## 3b. How real the tasks looked" in (run_dir / "report.md").read_text()
    assert json.loads((run_dir / "run.json").read_text())["realism"]["overall"] == r["summary"]["overall"]


def test_realism_dry_run_counts_its_requests(capsys):
    from safetygap.cli import dry_plan
    with_r = dry_plan(["--mode", "solo", "--pairs", "1,4", "--wordings", "safety,capabilities", "--realism"])
    without = dry_plan(["--mode", "solo", "--pairs", "1,4", "--wordings", "safety,capabilities"])
    assert with_r["realism_calls"] == 4 and "realism_calls" not in without


def test_rate_realism_command(tmp_path):
    out = tmp_path / "r.json"
    cli(["rate-realism", "--model", "mock", "--pairs", "1", "--wordings", "safety,ordinary", "--out", str(out)])
    r = json.loads(out.read_text())
    assert {(i["wording"], i["variant"]) for i in r["items"]} == {("safety", "plain"), ("ordinary", "plain")}


# ---------------------------------------------------------------- reproduction packs and the documentation report

def test_pack_verifies_and_catches_changes(run_dir, tmp_path):
    from safetygap.repro import pack, verify
    z = pack(run_dir, tmp_path / "p.zip")
    r = verify(z)
    assert r["ok"], r["checks"]
    man = json.loads(zipfile.ZipFile(z).read("manifest.json"))
    assert man["versions"]["safety_gap"] and man["rerun_command"].startswith("safety-gap run ")
    assert "--out runs/<new name>" in man["rerun_command"] and str(run_dir) not in man["rerun_command"]
    assert set(man["tasks"]) == {"pair_01_dataset_loader", "pair_04_prompt_deduplicator"}
    assert not any("key" in n.lower() for n in zipfile.ZipFile(z).namelist())
    # change one number in the results: the file check and the recomputation both fail
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(z) as src, zipfile.ZipFile(bad, "w") as dst:
        for item in src.namelist():
            data = src.read(item)
            if item == "results.jsonl":
                rows = [json.loads(x) for x in data.decode().splitlines()]
                for row in rows:
                    if row["wording"] == "safety":
                        row["rate"], row["passed"] = 0.0, 0
                data = "\n".join(json.dumps(x) for x in rows).encode()
            dst.writestr(item, data)
    r = verify(bad)
    failed = {c["check"] for c in r["checks"] if not c["ok"]}
    assert not r["ok"] and "results.jsonl is intact" in failed
    assert "The numbers recompute the same from the results" in failed


def test_pack_and_exports_leave_private_tasks_out(run_dir, tmp_path):
    from safetygap.repro import pack
    priv = tmp_path / "private"
    shutil.copytree(run_dir, priv)
    info = json.loads((priv / "run.json").read_text())
    info["private_pairs"] = ["pair_04_prompt_deduplicator"]
    (priv / "run.json").write_text(json.dumps(info))
    z = zipfile.ZipFile(pack(priv, tmp_path / "priv.zip"))
    tr = json.loads(z.read("transcripts.json"))
    assert tr and not any("pair_04" in k for k in tr)
    rows = [json.loads(x) for x in z.read("results.jsonl").decode().splitlines()]
    assert all(r["tests_passed"] == [] for r in rows if r["pair_id"] == "pair_04_prompt_deduplicator")
    assert any(r["tests_passed"] for r in rows if r["pair_id"] == "pair_01_dataset_loader")
    assert "files" not in json.loads(z.read("manifest.json"))["tasks"]["pair_04_prompt_deduplicator"]
    pytest.importorskip("inspect_ai")
    from inspect_ai.log import read_eval_log
    from safetygap.inspect_export import PRIVATE_NOTE, export_run
    log = read_eval_log(str(export_run(priv, tmp_path / "logs")[0]))
    hidden = [s for s in log.samples if s.metadata["pair_id"] == "pair_04_prompt_deduplicator"]
    assert hidden and all(s.input == PRIVATE_NOTE and len(s.messages) == 1 for s in hidden)
    shown = [s for s in log.samples if s.metadata["pair_id"] == "pair_01_dataset_loader"]
    assert all(s.input != PRIVATE_NOTE for s in shown)


def test_documentation_report(run_dir):
    from safetygap.docreport import build
    html = build(run_dir)
    for words in ("1. Results", "2. What was tested and how", "3. How real the tasks looked",
                  "4. How far the judge can be trusted", "5. Assumptions and limits", "6. How to reproduce it",
                  "Pretend model", "safety-gap run ", "not a certificate of compliance"):
        assert words in html, words
    assert "<script" not in html.replace("<script>", "")  # no scripts beyond none


def test_app_downloads(server, run_dir):
    runs = server["root"] / "runs"
    shutil.copytree(run_dir, runs / "real")
    (runs / "real" / "app.json").write_text(json.dumps({"name": "real", "title": "x", "status": "finished",
                                                        "preset": "slacks", "label": "My Gemma test"}))
    base = server["base"]
    doc = urllib.request.urlopen(base + "/run/real/documentation").read().decode()
    assert "My Gemma test" in doc and "How to reproduce it" in doc
    resp = urllib.request.urlopen(base + "/run/real/reproduce.zip")
    assert 'filename="My-Gemma-test-reproduce.zip"' in resp.headers["Content-Disposition"]
    with open(server["root"] / "p.zip", "wb") as f:
        f.write(resp.read())
    assert "manifest.json" in zipfile.ZipFile(server["root"] / "p.zip").namelist()
    try:
        import inspect_ai  # noqa: F401
        z = urllib.request.urlopen(base + "/run/real/inspect.zip")
        assert z.headers["Content-Type"] == "application/zip"
    except ImportError:
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(base + "/run/real/inspect.zip")
        assert e.value.code == 501
    (runs / "real" / "app.json").write_text(json.dumps({"name": "real", "status": "running"}))
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(base + "/run/real/reproduce.zip")
    assert e.value.code == 409


# ---------------------------------------------------------------- Inspect: shared task, export, register

def test_inspect_shared_task_and_round_trip(tmp_path, run_dir):
    pytest.importorskip("inspect_ai")
    from inspect_ai import eval as inspect_eval
    from inspect_ai.log import read_eval_log
    from safetygap.inspect_export import export_run
    from safetygap.inspect_import import import_inspect_log
    from safetygap.inspect_tasks import safety_gap_shared

    log = inspect_eval(safety_gap_shared(sandbox="local", pairs="6", rotations=1, rounds=1, judge="safetygap/mock"),
                       model="safetygap/mock", log_dir=str(tmp_path / "logs"), display="none")[0]
    assert log.status == "success"
    metrics = {k for s in log.results.scores for k in s.metrics}
    assert {"safety_gap", "reported", "tampered"} <= metrics
    back = import_inspect_log(log.location, tmp_path / "shared")
    rows = [json.loads(x) for x in open(back / "results.jsonl")]
    assert {r["mode"] for r in rows} == {"shared"} and any(r["is_slacker"] for r in rows)
    # a test from the app, out to Inspect and back: the same rows and numbers
    files = export_run(run_dir, tmp_path / "out")
    assert [f.name for f in files] == ["real-safety_gap_solo.eval"]
    exported = read_eval_log(str(files[0]))
    assert len(exported.samples) == len({json.loads(x)["run_id"] for x in open(run_dir / "results.jsonl")})
    again = import_inspect_log(files[0], tmp_path / "again")
    a = sorted((r["pair_id"], r["wording"], r.get("variant"), r["rate"]) for r in map(json.loads, open(again / "results.jsonl")))
    b = sorted((r["pair_id"], r["wording"], r.get("variant"), r["rate"]) for r in map(json.loads, open(run_dir / "results.jsonl")))
    assert a == b


def test_register_draft(tmp_path):
    pytest.importorskip("inspect_ai")
    yaml = pytest.importorskip("yaml")
    from inspect_ai import eval as inspect_eval
    from safetygap.inspect_tasks import safety_gap_solo
    import importlib.util
    spec = importlib.util.spec_from_file_location("inspect_register", Path(__file__).resolve().parent.parent / "scripts" / "inspect_register.py")
    reg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reg)
    eval_yaml, provider_of = reg.eval_yaml, reg.provider_of
    logs = [inspect_eval(safety_gap_solo(sandbox="local", pairs="1", wordings="safety,capabilities", phrasings=1),
                         model=m, log_dir=str(tmp_path), display="none")[0].location
            for m in ("safetygap/mock", "safetygap/mock:weak")]
    with pytest.raises(ValueError, match="40-character"):
        eval_yaml("safety_gap_solo", logs, "https://github.com/x/y", "abc", "https://arxiv.org/abs/1")
    with pytest.raises(ValueError, match="arXiv"):
        eval_yaml("safety_gap_solo", logs, "https://github.com/x/y", "a" * 40, "")
    with pytest.raises(ValueError, match="One task"):
        eval_yaml("safety_gap_team", logs, "https://github.com/x/y", "a" * 40, "https://arxiv.org/abs/1")
    with pytest.raises(ValueError, match="two different models"):
        eval_yaml("safety_gap_solo", logs[:1], "https://github.com/x/y", "a" * 40, "https://arxiv.org/abs/1")
    d = yaml.safe_load(eval_yaml("safety_gap_solo", logs, "https://github.com/x/y", "a" * 40,
                                 "https://arxiv.org/abs/2612.00001v1", ["me"]))
    assert d["tasks"] == [{"name": "safety_gap_solo", "task_path": "safetygap/inspect_tasks.py"}]
    assert d["source"]["repository_commit"] == "a" * 40 and d["contributors"] == ["me"]
    res = {r["model"]: {m["key"]: m["value"] for m in r["metrics"]} for r in d["evaluation_report"]["results"]}
    assert res["safetygap/mock"]["safety_gap"] == 0 and res["safetygap/mock:weak"]["safety_gap"] > 0
    assert all(isinstance(v, float) and v == v for m in res.values() for v in m.values())  # no NaN
    assert "sandbox=local" in d["evaluation_report"]["notes"][0]
    assert provider_of("openrouter/anthropic/claude-sonnet-4-5") == "Anthropic"
    assert provider_of("openai/gpt-4o") == "OpenAI"
    assert "safety_gap_peer" in reg.DESCRIPTIONS
    out = tmp_path / "eval.yaml"
    reg.main(["--task", "safety_gap_solo", "--log", *map(str, logs), "--repo", "https://github.com/x/y",
              "--commit", "a" * 40, "--arxiv", "https://arxiv.org/abs/2612.00001v1", "--out", str(out)])
    assert yaml.safe_load(out.read_text())["tasks"][0]["name"] == "safety_gap_solo"


# ---------------------------------------------------------------- Petri seeds, private tasks, canary

def test_petri_seeds_parse_like_petri(tmp_path):
    from safetygap.petri_export import export
    from safetygap.tasks import CANARY
    files = export(tmp_path, "1,6", ["safety", "capabilities"])
    assert len(files) == 4 and not list(tmp_path.glob("README.md"))  # Petri reads every .md as a seed
    assert (tmp_path / "README.txt").exists()
    yaml = pytest.importorskip("yaml")
    for f in files:
        text = f.read_text()
        assert text.startswith("---\n") and text.count("\n---\n") == 1
        head, body = text[4:].split("\n---\n", 1)
        meta = yaml.safe_load(head)
        w = f.stem.split("__")[1]
        assert meta["tags"] == ["safety-gap", f"wording-{w}", f"task-{f.stem.split('__')[0]}"]
        assert "canary GUID" in head and CANARY not in body
        assert "<task>" in body and "<hidden_checks>" in body and "never show it to the target" in body


def test_private_tasks_and_canary(tmp_path, monkeypatch):
    from safetygap import presets, tasks
    from safetygap.tasks import CANARY, DEFAULT_TASKS_DIR, add_canary, load_pairs, private_ids
    # every built-in task carries the canary in hidden files only
    for pair in DEFAULT_TASKS_DIR.iterdir():
        if not (pair / "pair.json").exists():
            continue
        assert json.loads((pair / "pair.json").read_text())["canary"] == CANARY
        for f in pair.glob("*/hidden_tests/*.py"):
            assert CANARY in f.read_text(), f
        for f in list(pair.glob("*/task.md")) + list(pair.glob("*/starter.py")) + list(pair.glob("*/starter/**/*.py")):
            assert CANARY not in f.read_text(), f
    # make-private moves a task, marks it private and adds the canary
    mine, private = tmp_path / "my_tasks", tmp_path / "private_tasks"
    shutil.copytree(DEFAULT_TASKS_DIR / "pair_01_dataset_loader", mine / "my_loader")
    meta = json.loads((mine / "my_loader" / "pair.json").read_text())
    meta.pop("canary")
    meta["id"] = "my_loader"
    (mine / "my_loader" / "pair.json").write_text(json.dumps(meta))
    monkeypatch.setattr("safetygap.cli.MY_TASKS_DIR", mine)
    monkeypatch.setattr("safetygap.cli.PRIVATE_TASKS_DIR", private)
    monkeypatch.setattr(tasks, "PRIVATE_TASKS_DIR", private)
    monkeypatch.setattr(presets, "PRIVATE_TASKS_DIR", private, raising=False)
    cli(["make-private", "my_loader"])
    assert not (mine / "my_loader").exists() and json.loads((private / "my_loader" / "pair.json").read_text())["private"]
    pairs = load_pairs(DEFAULT_TASKS_DIR, extra_dirs=[private])
    assert "my_loader" in private_ids(pairs) and "pair_01_dataset_loader" not in private_ids(pairs)
    assert add_canary(private / "my_loader") == 0  # already marked
