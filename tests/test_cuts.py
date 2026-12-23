"""0.17 cut six options. New tests can't use them, but tests made before still open and show what they recorded."""
import json
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def old_test(tmp_path):
    """examples/mock_demo was made with 0.7: it has the status board and the neutral wording."""
    d = tmp_path / "old"
    shutil.copytree(ROOT / "examples" / "mock_demo", d)
    run = json.loads((d / "run.json").read_text())
    assert "status" in run["channels"] and "neutral" in run["wordings"]
    return d


def test_old_tests_with_retired_options_still_open(old_test):
    from safetygap.answer import for_test
    from safetygap.report import build_report
    from safetygap.summary import write_summary
    from safetygap.viewer import build_viewer
    s = write_summary(old_test)
    t = s["teams"][0]
    assert "status" in t["channels"] and "exposure" in t["contrasts"] and "hearing" in t["contrasts"]
    assert any("ordinary_minus_neutral" in m for m in s["solo"])
    report = build_report(old_test).read_text()
    assert "Status board" in report and "Ordinary − neutral" in report
    assert "Four channels" in build_viewer(old_test).read_text()
    assert for_test(old_test, "full")["available"]  # the retired "full" test still gives its answer


def test_retired_options_say_so(tmp_path, capsys):
    from safetygap.cli import main
    from safetygap.presets import PRESETS, build_args
    from safetygap.tasks import WORDINGS, load_pairs
    assert "full" not in PRESETS and WORDINGS == ("safety", "capabilities", "ordinary")
    with pytest.raises(ValueError, match="one question per test"):
        build_args("full", "quick", ["mock"], judge="mock")
    assert all("neutral" not in v for v in load_pairs().values())
    for argv, words in ((["--channel", "off,status"], "status-board channel was retired"),
                        (["--wordings", "safety,neutral"], "neutral wording was retired"),
                        (["--slacker-type", "arguer"], "open slacker"),
                        (["--slacker-type", "saboteur"], "add-slacker saboteur")):
        with pytest.raises(SystemExit) as e:
            main(["run", "--mode", "team", "--dry-run", *argv])
        assert words in str(e.value.code) + capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["inspect-register", "--help"])  # now scripts/inspect_register.py
    assert "invalid choice: 'inspect-register'" in capsys.readouterr().err


def test_add_slacker_command(tmp_path, monkeypatch, capsys):
    from safetygap import agents
    from safetygap.cli import main
    monkeypatch.setattr(agents, "MY_SLACKERS_DIR", tmp_path / "my_slackers")
    main(["add-slacker", "overclaimer"])
    assert "Added: Over-claimer" in capsys.readouterr().out
    main(["add-slacker", "overclaimer"])
    assert "Already added" in capsys.readouterr().out
    agents.set_slacker_type("custom:overclaimer")
    try:
        assert agents.slacker_base() == "overclaimer"
        assert agents.slacker_text().strip() == agents.SLACKER_EXAMPLES["overclaimer"]["text"].strip()
    finally:
        agents.set_slacker_type("astra")
