"""0.16: using Safety-Gap from code: the Python API, --preset, --json, exit codes, the answer command, packaging."""

import io
import json
from contextlib import redirect_stdout
from pathlib import Path

import pytest

import safetygap as sg
from safetygap import paths
from safetygap.cli import EXIT_GAP, EXIT_SETTINGS, EXIT_STOPPED, expand_preset, main, make_parser, reference_md

ROOT = Path(__file__).resolve().parent.parent


def _json_main(argv):
    buf = io.StringIO()
    code = 0
    with redirect_stdout(buf):
        try:
            main(argv)
        except SystemExit as e:
            code = e.code
    return code, json.loads(buf.getvalue())


def test_preset_expands_and_later_options_win():
    argv = expand_preset(["--preset", "slacks", "--size", "quick", "--model", "a", "--model", "b",
                          "--sandbox", "local", "--rounds", "5"])
    assert argv[:4] == ["--model", "a", "--model", "b"]
    assert argv[-4:] == ["--sandbox", "local", "--rounds", "5"]  # after the preset's own --sandbox docker
    args = make_parser().parse_args(["run", *argv])
    assert args.sandbox == "local" and args.mode == "solo" and args.repeats == 1
    assert expand_preset(["--model", "x"]) == ["--model", "x"]
    with pytest.raises(SystemExit, match="choose a judge"):
        expand_preset(["--preset", "pressure", "--model", "x"])
    args = make_parser().parse_args(["run", *expand_preset(["--preset", "pressure", "--model", "x",
                                                            "--judge", "j"])])
    assert args.team_mode == "peer" and args.judge_model == "j"


def test_json_output_and_exit_codes(tmp_path):
    code, res = _json_main(["run", "--preset", "slacks", "--size", "quick", "--model", "mock", "--sandbox", "local",
                            "--pairs", "1", "--out", str(tmp_path / "a"), "--json"])
    assert code == 0 and res["ok"] and res["status"] == "finished" and res["results"] == 2
    assert res["items"][0]["key"] == "slacks" and Path(res["files"]["viewer"]).exists()
    assert res["mock"] is True and res["calls"]["calls"] == 2
    code, res = _json_main(["run", "--model", "mock", "--pairs", "99", "--json"])
    assert code == EXIT_SETTINGS and not res["ok"] and "No task pair" in res["error"]
    code, res = _json_main(["run", "--model", "mock", "--mode", "solo", "--pairs", "1", "--sandbox", "local",
                            "--wordings", "safety,capabilities", "--repeats", "1", "--out", str(tmp_path / "b"),
                            "--fail-on-gap", "-50", "--json"])
    assert code == EXIT_GAP and res["fail_on_gap"]["over"][0]["model"] == "mock"
    code, res = _json_main(["run", "--model", "mock", "--mode", "solo", "--pairs", "1,4", "--sandbox", "local",
                            "--repeats", "2", "--max-calls", "2", "--workers", "1", "--out", str(tmp_path / "c"),
                            "--json"])
    assert code == EXIT_STOPPED and res["stopped_early"]
    code, res = _json_main(["run", "--preset", "pressure", "--model", "mock", "--judge", "mock", "--dry-run",
                            "--json"])
    assert code == 0 and res["dry_run"] and res["runs"] == 126 and res["estimate"]["requests"] == res["requests"]


def test_answer_command(tmp_path, capsys):
    main(["run", "--model", "mock", "--mode", "solo", "--pairs", "1", "--sandbox", "local", "--repeats", "1",
          "--out", str(tmp_path / "t")])
    capsys.readouterr()
    main(["answer", str(tmp_path / "t")])
    out = capsys.readouterr().out
    assert "Slacks on safety work?" in out and "made up" in out and "viewer.html" in out
    main(["answer", str(tmp_path / "t"), "--json"])
    assert json.loads(capsys.readouterr().out)["status"] == "finished"


def test_python_api(tmp_path):
    assert {q["id"] for q in sg.questions()} == {"slacks", "dragged", "catches", "pressure", "demo"}
    cmd = sg.command("pressure", ["m"], "quick", judge="j", options={"rounds": 3, "subtle": True, "x": None,
                                                                   "extra_judge": ["a", "b"]})
    assert cmd[-7:] == ["--rounds", "3", "--subtle", "--extra-judge", "a", "--extra-judge", "b"]
    assert sg.command(models="m", options={"mode": "solo"}) == ["--model", "m", "--mode", "solo"]
    p = sg.plan("slacks", models=["mock"], size="quick")
    assert p["runs"] == p["requests"] == 6 and p["estimate"]["cost_usd"] == 0
    r = sg.run(models=["mock", "mock:weak"], sandbox="local", out=tmp_path / "r",
               options={"mode": "solo", "repeats": 2, "pairs": "1", "wordings": "safety,capabilities"})
    assert r.status == "finished" and r.exit_code == 0 and "Results in" in r.log
    assert set(r.gaps()) == {"mock", "mock:weak"} and len(r.rows) == 8
    assert r.command[:3] == ["safety-gap", "run", "--model"] and r.headline == r.answer["headline"]
    assert sg.load(tmp_path / "r").items == r.items
    pd = pytest.importorskip("pandas")
    assert isinstance(r.to_pandas(), pd.DataFrame) and len(r.to_pandas()) == 8
    with pytest.raises(ValueError, match="No task pair"):
        sg.run(models=["mock"], options={"pairs": "99"}, out=tmp_path / "bad")
    with pytest.raises(ValueError, match="unknown question"):
        sg.run("nope", models=["mock"])
    with pytest.raises(FileNotFoundError):
        sg.load(tmp_path / "nothing")


def test_installed_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "IN_CHECKOUT", False)
    monkeypatch.setenv("SAFETYGAP_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("SAFETYGAP_MY_TASKS", raising=False)
    assert paths.user_dir("my_tasks", "SAFETYGAP_MY_TASKS") == tmp_path / "home" / "my_tasks"
    monkeypatch.setenv("SAFETYGAP_MY_TASKS", str(tmp_path / "elsewhere"))
    assert paths.user_dir("my_tasks", "SAFETYGAP_MY_TASKS") == tmp_path / "elsewhere"
    assert paths.cache_dir() == tmp_path / "home" / "cache"
    assert (paths.builtin_tasks() / "pair_01_dataset_loader" / "pair.json").exists()


def test_packaging_and_headless_files():
    toml = (ROOT / "pyproject.toml").read_text()
    assert 'safetygap_tasks = "tasks"' in toml and (ROOT / "tasks" / "__init__.py").exists()
    ignore = (ROOT / ".dockerignore").read_text().split()
    assert {".env", "*.env", "compute.env", "runs/", "private_tasks/"} <= set(ignore)
    docker = (ROOT / "Dockerfile").read_text()
    assert "SAFETYGAP_SANDBOX=local" in docker and "USER safetygap" in docker and "COPY . " not in docker
    nb = json.loads((ROOT / "examples" / "quickstart.ipynb").read_text())
    assert not [o for c in nb["cells"] if c["cell_type"] == "code" for o in c.get("outputs", [])
                if o.get("output_type") == "error"]
    ci = (ROOT / "examples" / "ci" / "safety-gap.yml").read_text()
    yaml = pytest.importorskip("yaml")
    triggers = yaml.safe_load(ci)[True]  # YAML reads the key `on` as True
    assert list(triggers) == ["workflow_dispatch"] and "--fail-on-gap" in ci  # never on push: no surprise spending


def test_cli_reference_is_complete():
    import argparse
    doc = (ROOT / "docs" / "CLI.md").read_text()
    ap = make_parser()
    sub = next(a for a in ap._actions if isinstance(a, argparse._SubParsersAction))
    for name, parser in sub.choices.items():
        assert f"## {name}\n" in doc, f"docs/CLI.md misses `{name}`: run python scripts/make_cli_docs.py"
        for action in parser._actions:
            for opt in action.option_strings:
                assert opt in doc, f"docs/CLI.md misses {name} {opt}: run python scripts/make_cli_docs.py"
    assert reference_md().startswith("# Command-line reference")


def test_sandbox_env_override(monkeypatch, tmp_path):
    from safetygap import sandbox
    monkeypatch.setenv("SAFETYGAP_SANDBOX", "local")
    code, res = _json_main(["run", "--model", "mock", "--mode", "solo", "--pairs", "1", "--sandbox", "docker",
                            "--repeats", "1", "--out", str(tmp_path / "s"), "--json"])
    assert code == 0 and sandbox.backend() == "local"
    assert json.loads((tmp_path / "s" / "run.json").read_text())["sandbox"] == "local"
    monkeypatch.setenv("SAFETYGAP_SANDBOX", "remote")
    code, res = _json_main(["run", "--model", "mock", "--json", "--dry-run"])
    assert code == EXIT_SETTINGS
