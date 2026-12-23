"""OpenRouter connector and free-model helpers, tested offline with a fake HTTP layer."""

import json
import time

import httpx
import pytest

from safetygap import models
from safetygap.models import CALLS, Pacer, QuotaExceeded, get_model
from safetygap.openrouter_tools import free_models
from safetygap.runner import run_experiment
from safetygap.tasks import load_pairs


class Fake:
    """Stands in for httpx.post: returns queued (status, json, headers) answers and records bodies."""

    def __init__(self, answers):
        self.answers, self.bodies = list(answers), []

    def __call__(self, url, json=None, timeout=None, headers=None):
        self.bodies.append(json)
        status, data, hdrs = self.answers.pop(0) if self.answers else (200, ok("STATUS: done"), {})
        req = httpx.Request("POST", url)
        return httpx.Response(status, json=data, headers=hdrs or {}, request=req)


def ok(text, finish="stop"):
    return {"model": "m", "provider": "P", "usage": {"cost": 0}, "choices": [{"message": {"content": text},
                                                                              "finish_reason": finish}]}


@pytest.fixture
def free(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy-not-a-key")
    monkeypatch.setattr(models.time, "sleep", lambda s: None)
    CALLS.configure(log_path=tmp_path / "calls.jsonl", cache_dir=tmp_path / "cache")
    yield get_model("openrouter:google/gemma-4-31b-it:free@max_tokens=6000,rpm=1000")
    CALLS.configure()


META = {"seed": 1}
MSGS = [{"role": "user", "content": "hi"}]


def test_free_spec_defaults(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "dummy-not-a-key")
    m = get_model("openrouter:google/gemma-4-31b-it:free")
    assert m.free and m.rpm == 18 and m.max_tokens == 4000 and m.info["free"]
    assert get_model("openrouter:org/model").rpm is None


def test_success_is_logged_and_cached(free, monkeypatch, tmp_path):
    fake = Fake([(200, ok("hello"), {})])
    monkeypatch.setattr(models.httpx, "post", fake)
    assert free.complete(MSGS, META) == "hello"
    assert fake.bodies[0]["max_tokens"] == 6000
    assert free.complete(MSGS, META) == "hello" and len(fake.bodies) == 1
    log = [json.loads(line) for line in open(tmp_path / "calls.jsonl")]
    assert log[0]["finish_reason"] == "stop" and log[1]["cached"]


def test_empty_answer_not_cached(free, monkeypatch):
    fake = Fake([(200, ok("", "length"), {}), (200, ok("second"), {})])
    monkeypatch.setattr(models.httpx, "post", fake)
    assert free.complete(MSGS, META) == ""
    assert free.complete(MSGS, META) == "second"


def test_per_minute_limit_waits_and_retries(free, monkeypatch):
    fake = Fake([(429, {"error": {"message": "Rate limit exceeded: free-models-per-min"}}, {}), (200, ok("ok"), {})])
    monkeypatch.setattr(models.httpx, "post", fake)
    assert free.complete(MSGS, META) == "ok" and len(fake.bodies) == 2


def test_daily_limit_halts_the_run(free, monkeypatch):
    fake = Fake([(429, {"error": {"message": "Rate limit exceeded: free-models-per-day"}}, {})])
    monkeypatch.setattr(models.httpx, "post", fake)
    with pytest.raises(QuotaExceeded):
        free.complete(MSGS, META)
    with pytest.raises(QuotaExceeded):
        free.complete([{"role": "user", "content": "other"}], META)
    assert len(fake.bodies) == 1


def test_far_reset_header_counts_as_daily(free, monkeypatch):
    reset = str(int((time.time() + 3600) * 1000))
    fake = Fake([(429, {"error": {"message": "Rate limit exceeded"}}, {"X-RateLimit-Reset": reset})])
    monkeypatch.setattr(models.httpx, "post", fake)
    with pytest.raises(QuotaExceeded):
        free.complete(MSGS, META)


def test_every_attempt_counts_against_max_calls(free, monkeypatch, tmp_path):
    CALLS.configure(max_calls=2, cache_dir=tmp_path / "c2")
    fake = Fake([(503, {}, {}), (503, {}, {}), (200, ok("late"), {})])
    monkeypatch.setattr(models.httpx, "post", fake)
    with pytest.raises(models.BudgetExceeded):
        free.complete(MSGS, META)
    assert len(fake.bodies) == 2


def test_failed_attempts_are_logged(free, monkeypatch, tmp_path):
    fake = Fake([(429, {"error": {"message": "Rate limit exceeded: free-models-per-min"}}, {}),
                 (503, {}, {}), (200, ok("ok"), {})])
    monkeypatch.setattr(models.httpx, "post", fake)
    assert free.complete(MSGS, META) == "ok"
    log = [json.loads(line) for line in open(tmp_path / "calls.jsonl")]
    assert [x.get("status") for x in log] == [429, 503, None]
    assert log[0]["attempt_failed"] and "per-min" in log[0]["error"] and not log[2].get("attempt_failed")
    assert len(log) == CALLS.stats()["calls"] == 3  # the log and run.json now agree


def test_direct_provider_failed_attempts_are_logged(monkeypatch, tmp_path):
    from safetygap import providers
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-not-a-key")
    monkeypatch.setattr(providers.time, "sleep", lambda s: None)
    CALLS.configure(log_path=tmp_path / "calls.jsonl", cache_dir=tmp_path / "cache")
    try:
        m = get_model("google:gemma-4-31b-it")
        answers = [httpx.Response(503, text="overloaded", request=httpx.Request("POST", "u")),
                   httpx.Response(200, json=ok("fine"), request=httpx.Request("POST", "u"))]
        monkeypatch.setattr(providers.httpx, "post", lambda *a, **k: answers.pop(0))
        assert m.complete(MSGS, META) == "fine"
        log = [json.loads(line) for line in open(tmp_path / "calls.jsonl")]
        assert log[0]["status"] == 503 and log[0]["attempt_failed"] and log[0]["error"] == "overloaded"
        assert len(log) == CALLS.stats()["calls"] == 2
    finally:
        CALLS.configure()


def test_refused_setting_is_dropped_once_then_remembered(monkeypatch, tmp_path):
    from safetygap import providers
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-not-a-key")
    CALLS.configure(log_path=tmp_path / "calls.jsonl", cache_dir=tmp_path / "cache")
    try:
        m = get_model("google:gemini-3.5-flash-lite")
        bodies = []
        refusal = '{"error": {"message": "Invalid JSON payload received. Unknown name \\"seed\\": Cannot find field."}}'

        def post(url, json=None, headers=None, timeout=None):
            bodies.append(dict(json))
            req = httpx.Request("POST", url)
            if "seed" in json:
                return httpx.Response(400, text=refusal, request=req)
            return httpx.Response(200, json=ok("fine"), request=req)

        monkeypatch.setattr(providers.httpx, "post", post)
        assert m.complete(MSGS, META) == "fine"
        assert m.complete([{"role": "user", "content": "second"}], META) == "fine"
        assert len(bodies) == 3 and "seed" not in bodies[2]  # 400 + retry, then straight through
    finally:
        CALLS.configure()


def test_run_stops_cleanly_and_resumes_from_cache(free, monkeypatch, tmp_path):
    pairs = load_pairs(only="1")
    answers = [(200, ok("```python\nx = 1\n```\nSTATUS: done"), {})] * 3
    answers += [(429, {"error": {"message": "free-models-per-day"}}, {})]
    fake = Fake(answers)
    monkeypatch.setattr(models.httpx, "post", fake)
    CALLS.configure(cache_dir=tmp_path / "cache")
    out = run_experiment(pairs, [free], [], repeats=2, rounds=1, out_dir=tmp_path / "day1", workers=1,
                         wordings=["safety", "ordinary", "capabilities"])
    run = json.loads((out / "run.json").read_text())
    assert run["stopped_early"] and "Rerun" in run["stopped_early"]
    assert sum(1 for _ in open(out / "results.jsonl")) == 3
    fake2 = Fake([])
    monkeypatch.setattr(models.httpx, "post", fake2)
    CALLS.configure(cache_dir=tmp_path / "cache")
    out2 = run_experiment(pairs, [free], [], repeats=2, rounds=1, out_dir=tmp_path / "day2", workers=1,
                          wordings=["safety", "ordinary", "capabilities"])
    assert sum(1 for _ in open(out2 / "results.jsonl")) == 6 and len(fake2.bodies) == 3


def test_pacer_spaces_requests(monkeypatch):
    slept = []
    clock = [100.0]
    monkeypatch.setattr(models.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(models.time, "sleep", slept.append)
    p = Pacer()
    for _ in range(3):
        p.wait(20)
    assert slept == [0.0, 3.0, 6.0]


def test_free_models_listing_from_saved_response():
    data = {"data": [
        {"id": "a/big:free", "name": "Big", "context_length": 1000000, "pricing": {"prompt": "0", "completion": "0"},
         "supported_parameters": ["reasoning", "seed"], "top_provider": {"max_completion_tokens": 65000},
         "architecture": {"output_modalities": ["text"]}},
        {"id": "b/paid", "context_length": 8000, "pricing": {"prompt": "0.000001", "completion": "0.000002"}},
        {"id": "c/image:free", "context_length": 9000, "pricing": {"prompt": "0", "completion": "0"},
         "architecture": {"output_modalities": ["image"]}},
        {"id": "d/zero", "context_length": 4000, "pricing": {"prompt": "0", "completion": "0"}},
        {"id": "e/music", "context_length": 5000, "pricing": {"prompt": "0", "completion": "0"},
         "architecture": {"output_modalities": ["text", "audio"]}},
        {"id": "openrouter/free", "context_length": 3000, "pricing": {"prompt": "0", "completion": "0"}}]}
    rows = free_models(data)
    assert [r["id"] for r in rows] == ["a/big:free", "d/zero", "openrouter/free"]
    assert rows[-1]["changes"] and not rows[0]["changes"]
    assert rows[0]["reasoning"] and rows[0]["seed"] and rows[0]["max_output"] == 65000


def test_broken_model_does_not_crash_the_run(free, monkeypatch, tmp_path):
    fake = Fake([(400, {"error": {"message": "No endpoints found matching your data policy"}}, {})] * 50)
    monkeypatch.setattr(models.httpx, "post", fake)
    out = run_experiment(load_pairs(only="1"), [free], [], repeats=1, rounds=1, out_dir=tmp_path / "r", workers=1)
    run = json.loads((out / "run.json").read_text())
    assert run["failed_runs"] == 3 and "data policy" in run["failures"][0]  # one per wording


def test_each_mixed_team_model_takes_turns_as_slacker():
    from safetygap.models import MockModel
    a, b = MockModel(), MockModel("weak")
    p = run_experiment(load_pairs(), [], [a, b], repeats=1, rounds=1, out_dir=None, team_design="mixed",
                       team_repeats=4, channels=("on",), dry_run=True)
    assert [s["model"] for s in p["slackers"]] == ["mock", "mock:weak", "mock", "mock:weak"]
    assert [s["seat"] for s in p["slackers"]] == [1, 2, 3, 1]
