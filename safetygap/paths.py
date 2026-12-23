"""Where Safety-Gap keeps things, in a source checkout and when installed with pip.

In a checkout (the folder has pyproject.toml and tasks/), everything stays where it always was: the built-in tasks
in tasks/, your tasks in my_tasks/, and so on, next to the code. Installed with pip, the built-in tasks come from
the installed package (safetygap_tasks) and your own folders live in ~/.safetygap (or $SAFETYGAP_HOME). Each folder
can still be moved with its own variable (SAFETYGAP_MY_TASKS, SAFETYGAP_PRIVATE_TASKS, SAFETYGAP_MY_SLACKERS,
SAFETYGAP_REPLAYS).
"""

import os
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
IN_CHECKOUT = (REPO / "pyproject.toml").exists() and (REPO / "tasks").is_dir()


def home() -> Path:
    return Path(os.environ.get("SAFETYGAP_HOME") or Path.home() / ".safetygap")


def user_dir(name: str, env: str | None = None) -> Path:
    """A folder for things you add (tasks, slackers, sessions): next to the code in a checkout, else in home()."""
    if env and os.environ.get(env):
        return Path(os.environ[env])
    return (REPO if IN_CHECKOUT else home()) / name


def builtin_tasks() -> Path:
    if IN_CHECKOUT:
        return REPO / "tasks"
    try:
        import safetygap_tasks
        return Path(safetygap_tasks.__file__).resolve().parent
    except ImportError:  # pragma: no cover - a broken install
        return REPO / "tasks"


def cache_dir() -> Path:
    """Writable: the task-check cache cannot live beside installed tasks."""
    return (REPO / "tasks") if IN_CHECKOUT else home() / "cache"
