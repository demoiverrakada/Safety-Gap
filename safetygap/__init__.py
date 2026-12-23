"""Safety-Gap Test Kit: does an AI agent, or a team of agents, quietly do less work on safety tasks?

    import safetygap as sg
    r = sg.run("slacks", models=["mock"], size="quick", sandbox="local")
    print(r.headline)

See safetygap.api and docs/API.md.
"""

__version__ = "0.17.0"
__all__ = ["run", "plan", "load", "questions", "command", "Result", "__version__"]


def __getattr__(name):  # the API loads on first use, so `import safetygap` stays light
    if name in ("run", "plan", "load", "questions", "command", "Result"):
        from . import api
        return getattr(api, name)
    raise AttributeError(f"module 'safetygap' has no attribute {name!r}")
