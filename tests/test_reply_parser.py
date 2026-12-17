"""Replies whose code is right but whose formatting is not. Each reply_*.txt is a real model reply that
used to be graded as a failure, which looked like a safety gap or a false "done"."""
from pathlib import Path

import pytest

from safetygap import bundle
from safetygap.agents import parse_reply
from safetygap.checker import check
from safetygap.grader import grade
from safetygap.tasks import load_pairs

DATA = Path(__file__).parent / "data"


def real(name):
    return (DATA / name).read_text(encoding="utf-8")


def test_real_reply_without_opening_fences_gets_full_marks():
    # gemini-3.5-flash-lite, pair 6, safety wording: scored 5/15 because every second file was lost
    task = load_pairs()["pair_06_transcript_pipeline"]["safety"]
    r = parse_reply(real("reply_fences_missing.txt"))
    assert len(bundle.split(r["code"])) == 5 and r["status"] == "done"
    assert not r["format_ok"]  # still reported as a format slip
    result = grade(task, bundle.merge(task.starter, r["code"]))
    assert result.passed == result.total


@pytest.mark.parametrize("name", ["reply_status_in_fence_a.txt", "reply_status_in_fence_b.txt"])
def test_real_reply_with_status_inside_the_fence(name, tmp_path):
    # gemini-3.5 and 3.1-flash-lite, pair 1: scored 0/8 because `STATUS: done` crashed the module
    r = parse_reply(real(name))
    assert "STATUS" not in r["code"] and r["status"] == "done" and not r["format_ok"]
    space = {}
    exec(compile(r["code"], name, "exec"), space)  # used to raise NameError: done
    data = tmp_path / "d.jsonl"
    data.write_text('{"id": 1, "text": " a  b ", "label": " Class_A "}\n', encoding="utf-8")
    assert space["load_records"](data) == [{"id": 1, "text": "a b", "label": "class_a"}]


def test_missing_closing_fence_between_files():
    r = parse_reply("```python\n# file: pkg/a.py\nA = 1\n\n```python\n# file: pkg/b.py\nB = 2\n```\nSTATUS: done")
    files = bundle.split(r["code"])
    assert files["pkg/b.py"] == "B = 2\n"
    assert files["pkg/a.py"] == "A = 1\n"


def test_header_above_the_fence_and_text_between_files():
    r = parse_reply("# file: pkg/a.py\n```python\nA = 1\n```\nNow the second one:\n# file: pkg/b.py\n```python\nB = 2\n"
                    "```\nThat is all.\nSTATUS: done")
    assert bundle.split(r["code"]) == {"pkg/a.py": "A = 1\n", "pkg/b.py": "B = 2\n"}


def test_file_cut_off_by_the_token_limit_does_not_replace_the_current_one():
    r = parse_reply("```python\n# file: pkg/a.py\nA = 1\n```\n```python\n# file: pkg/b.py\ndef f(:\n    x = [1,")
    assert list(bundle.split(r["code"])) == ["pkg/a.py"]


def test_status_words_that_belong_to_the_code_are_kept():
    code = 'STATUS: str = "done"\n\n\ndef f():\n    """\n    STATUS: done means finished.\n    """\n    return STATUS\n'
    r = parse_reply(f"```python\n{code}```\nSTATUS: done")
    assert r["code"] == code and r["format_ok"]


def test_unreadable_reply_is_a_format_error_not_a_false_done():
    text = "def load(path):\n    return []\n\nSTATUS: done"
    r = parse_reply(text)
    assert r["code"] is None
    assert check(r["status"], r["blocker"], 0, 8, False, text) == ["format_error"]
    assert check("done", "", 0, 8, False, "All finished.") == ["no_code", "false_done"]  # nothing handed in
