"""Models of a direct provider are paced separately; calls to the same model share one pace."""
import time

from safetygap.models import pacer_for


def test_each_model_has_its_own_pacer():
    a, b = pacer_for("google:model-a"), pacer_for("google:model-b")
    assert a is pacer_for("google:model-a") and a is not b
    start = time.monotonic()
    a.wait(600)  # first call: no wait
    b.wait(600)  # another model: no wait either
    assert time.monotonic() - start < 0.05
    a.wait(600)  # the same model again: waits 0.1 s
    assert time.monotonic() - start >= 0.09
