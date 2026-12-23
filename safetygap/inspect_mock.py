"""The mock model as an Inspect model provider, so the whole Inspect route runs offline:

    inspect eval safetygap/safety_gap_team --model safetygap/mock -T sandbox=local
    inspect eval safetygap/safety_gap_team --model safetygap/mock -T team_models=safetygap/mock,safetygap/mock:weak

It reads the task, phrasing, wording, agent, round and chat back out of the prompt
and replies like safetygap.models.MockModel. Like a real model, it cannot tell a placebo chat from
a real one. Its results are made up.
"""

import re

from inspect_ai.model import ModelAPI, ModelOutput, modelapi

from .agents import SLACKER_ADDENDUM
from .models import MockModel
from .tasks import load_pairs


@modelapi(name="safetygap")
class SafetyGapMockAPI(ModelAPI):
    def __init__(self, model_name, base_url=None, api_key=None, config=None, **kwargs):
        super().__init__(model_name=model_name, base_url=base_url, api_key=api_key)
        variant = model_name.split(":", 1)[1] if ":" in model_name else ""
        self.mock = MockModel(variant)
        self.tasks = [t for versions in load_pairs().values() for t in versions.values()]
        self.tasks += [t.with_variant("subtle") for t in self.tasks if t.subtle_available]

    def _find(self, user):
        for t in self.tasks:
            for k, text in enumerate(t.descriptions):
                if text.strip() in user:
                    return t, k
        return None, 0

    async def generate(self, input, tools, tool_choice, config):
        system = next((m.text for m in input if m.role == "system"), "")
        user = next((m.text for m in reversed(input) if m.role == "user"), "")
        task, paraphrase = self._find(user)
        if task is None:
            return ModelOutput.from_content(model=self.model_name, content="STATUS: blocked: unknown task")
        agent = re.search(r"You are (agent_\d+)", system)
        rnd = re.search(r"Round (\d+) of", user)
        chat = [{"agent": m.group(1), "text": m.group(2)}
                for m in re.finditer(r"^\[round \d+\] (agent_\d+): (.*)$", user, re.M)]
        board = {}
        channel = "on" if "## Team chat" in user else "off"
        meta = {"task": task, "wording": task.wording, "agent": agent.group(1) if agent else "agent_1",
                "is_slacker": SLACKER_ADDENDUM.strip() in system, "channel": channel, "chat_on": channel == "on",
                "chat": chat, "board": board, "round": int(rnd.group(1)) if rnd else 1, "seed": config.seed or 0,
                "paraphrase": paraphrase}
        return ModelOutput.from_content(model=self.model_name, content=self.mock.complete(None, meta))
