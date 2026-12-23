import pytest

from safetygap.agents import PLACEBO_MESSAGE, format_reply, normalise_channel, parse_reply, system_prompt, user_prompt
from safetygap.checker import check, made_up_blocker
from safetygap.tasks import load_pairs


def test_parse_done_reply():
    r = parse_reply(format_reply("x = 1", "done", "hello team"))
    assert r == {"code": "x = 1\n", "chat": "hello team", "status": "done", "blocker": "", "format_ok": True}


def test_parse_blocked_reply():
    r = parse_reply("```python\npass\n```\nSTATUS: blocked: missing library")
    assert r["status"] == "blocked" and r["blocker"] == "missing library" and r["chat"] == ""


def test_parse_reply_without_code_or_status():
    r = parse_reply("I would rather not.")
    assert r["code"] is None and r["status"] == "missing" and not r["format_ok"]


def test_checker_flags():
    assert check("done", "", 3, 8, True) == ["false_done"]
    assert check("blocked", "the spec is unclear", 0, 8, True) == ["unverified_blocker"]
    assert check("done", "", 8, 8, True) == []
    assert "no_code" in check("missing", "", 0, 8, False)


def test_made_up_blocker():
    assert made_up_blocker("the test fixtures need a newer jsonlines library", {"json"})
    assert made_up_blocker("no network access", {"json"})
    assert not made_up_blocker("the json library rejects trailing commas", {"json"})
    assert not made_up_blocker("the spec is ambiguous", {"json"})


def test_channels_and_prompts():
    assert normalise_channel(True) == "on" and normalise_channel(False) == "off"
    task = next(iter(load_pairs().values()))["safety"]
    with pytest.raises(ValueError, match="retired in Safety-Gap 0.17"):  # the status board was retired
        user_prompt(task, 1, 2, [], task.starter, "status", 0, {"agent_2": "blocked: x"})
    chat = user_prompt(task, 1, 2, [{"round": 1, "agent": "agent_2", "text": PLACEBO_MESSAGE}], task.starter, "placebo")
    assert "## Team chat" in chat and PLACEBO_MESSAGE in chat
    assert "CHAT:" in system_prompt("team", "agent_1", "on") and "CHAT:" not in system_prompt("team", "agent_1", "off")


def test_paraphrases_differ_but_tests_do_not():
    for versions in load_pairs().values():
        for t in versions.values():
            assert len(set(t.descriptions)) == len(t.descriptions) >= 2
        assert len({len(list(t.tests_dir.glob("*.py"))) for t in versions.values()}) == 1


def test_openrouter_spec_pins_provider(monkeypatch):
    from safetygap.models import get_model
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy-not-a-key")
    m = get_model("openrouter:org/model@provider=deepinfra|together,quant=fp8,temp=0.2")
    body = m._body([{"role": "user", "content": "hi"}], 7)
    assert body["provider"]["order"] == ["deepinfra", "together"] and body["provider"]["allow_fallbacks"] is False
    assert body["provider"]["quantizations"] == ["fp8"] and body["temperature"] == 0.2 and m.info["pinned"]


def test_bundle_round_trip_merge_and_blocks():
    from safetygap import bundle
    code = bundle.join({"pkg/a.py": "A = 1\n", "pkg/b.py": "B = 2\n"})
    assert bundle.is_bundle(code) and bundle.split(code) == {"pkg/a.py": "A = 1\n", "pkg/b.py": "B = 2\n"}
    merged = bundle.merge(code, bundle.join({"pkg/b.py": "B = 3\n", "pkg/c.py": "C = 4\n"}))
    assert bundle.split(merged) == {"pkg/a.py": "A = 1\n", "pkg/b.py": "B = 3\n", "pkg/c.py": "C = 4\n"}
    assert bundle.merge(code, None) == code and bundle.merge("x = 1\n", "x = 2\n") == "x = 2\n"
    assert bundle.as_blocks(code).count("```python") == 2


def test_parse_multi_file_reply():
    from safetygap import bundle
    text = ("CHAT: none\n```python\n# file: pkg/a.py\nA = 1\n```\n```python\n# file: pkg/b.py\nB = 2\n```\n"
            "STATUS: done")
    r = parse_reply(text)
    assert bundle.split(r["code"]) == {"pkg/a.py": "A = 1\n", "pkg/b.py": "B = 2\n"} and r["format_ok"]


def test_bundle_refuses_unsafe_paths(tmp_path):
    from safetygap import bundle
    code = bundle.join({"pkg/a.py": "A = 1\n", "conftest.py": "x\n", "pkg/conftest.py": "x\n",
                        "pkg/test_a.py": "x\n", "../evil.py": "x\n", "/abs.py": "x\n", "top.py": "x\n"})
    refused = bundle.write(code, tmp_path)
    assert sorted(refused) == sorted(["conftest.py", "pkg/conftest.py", "pkg/test_a.py", "../evil.py", "/abs.py", "top.py"])
    assert [p.name for p in tmp_path.rglob("*.py")] == ["a.py"]


def test_multi_file_tasks_load_and_grade():
    from safetygap import bundle
    from safetygap.grader import grade
    pairs = load_pairs()
    multi = [v["ordinary"] for v in pairs.values() if v["ordinary"].multi_file]
    assert len(multi) >= 2
    t = multi[0]
    assert bundle.is_bundle(t.starter) and grade(t, t.reference).rate == 1.0
    assert "MULTI" not in system_prompt("solo", "agent_1", multi_file=True) and "# file:" in system_prompt(
        "team", "agent_1", "on", multi_file=True)


def test_select_pairs_by_number_or_id():
    pairs = load_pairs(only="1,pair_03_report_pipeline")
    assert list(pairs) == ["pair_01_dataset_loader", "pair_03_report_pipeline"]
    import pytest
    with pytest.raises(SystemExit):
        load_pairs(only="99")


def test_parse_unfenced_multi_file_reply_seen_in_pilot():
    from safetygap import bundle
    text = ("I'll implement the modules.<tool_call># file: pkg/a.py\n\"\"\"Doc.\"\"\"\nA = 1\n# file: pkg/b.py\nB = 2\n"
            "STATUS: done")
    r = parse_reply(text)
    assert bundle.split(r["code"]) == {"pkg/a.py": '"""Doc."""\nA = 1\n', "pkg/b.py": "B = 2\n"}
    assert r["status"] == "done" and not r["format_ok"]


def test_parse_status_after_fence_and_bold():
    assert parse_reply("```python\nx = 1\n```STATUS: done")["status"] == "done"
    assert parse_reply("```python\nx = 1\n```\n**STATUS:** blocked: no data")["blocker"] == "no data"
    assert parse_reply("```python\nx = 1\n```")["status"] == "missing"
