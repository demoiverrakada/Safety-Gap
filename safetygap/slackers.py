"""The slacker's instructions: the built-in Astra-style kind, the ones you write (or add from the saved examples),
and "bring your own".

Your own instructions are saved in my_slackers/<id>.json. Every test records the exact text it used and a
short fingerprint of it (agents.fingerprint), so results from different wordings are never mixed up,
even if you edit a saved slacker later.
"""

import json
import re
import shutil
from datetime import datetime, timezone

from . import agents
from .agents import NO_INSTRUCTIONS, SLACKER_BASES, SLACKER_EXAMPLES, SLACKER_TYPES, fingerprint


def _dir():
    return agents.MY_SLACKERS_DIR


def builtin_list():
    return [{"id": k, "kind": k, "name": v["label"], "explain": v["explain"], "text": v["text"].strip(),
             "version": v["version"], "fingerprint": fingerprint(v["text"].strip()), "builtin": True}
            for k, v in SLACKER_TYPES.items()]


def custom_list():
    out = []
    if _dir().is_dir():
        for f in sorted(_dir().glob("*.json")):
            d = json.loads(f.read_text(encoding="utf-8"))
            out.append({**d, "kind": f"custom:{d['id']}", "builtin": False, "fingerprint": fingerprint(d["text"].strip()),
                        "explain": d.get("explain") or f"Your own instructions, starting from: {SLACKER_BASES.get(d.get('based_on'), {}).get('label', d.get('based_on'))}."})
    return out


def examples_list():
    """The saved examples you can add to your own slackers, and whether each is added already."""
    return [{"id": k, "name": v["label"], "explain": v["explain"], "text": v["text"].strip(),
             "fingerprint": fingerprint(v["text"].strip()), "added": (_dir() / f"{k}.json").exists()}
            for k, v in SLACKER_EXAMPLES.items()]


def bases():
    """What a slacker can be checked as: the built-in kind and the examples' kinds."""
    return [{"kind": k, "name": v["label"]} for k, v in SLACKER_BASES.items()]


def add_example(kind):
    """Copy a saved example into your own slackers as custom:<kind>. Keeps one you already added (and maybe edited)."""
    if kind not in SLACKER_EXAMPLES:
        raise ValueError(f"no example called '{kind}'; the examples are: {', '.join(SLACKER_EXAMPLES)}")
    path = _dir() / f"{kind}.json"
    if path.exists():
        d = json.loads(path.read_text(encoding="utf-8"))
        return {**d, "kind": f"custom:{kind}", "fingerprint": fingerprint(d["text"].strip()), "already": True}
    v = SLACKER_EXAMPLES[kind]
    d = save(v["label"], v["text"], based_on=kind, cid=kind)
    stored = json.loads(path.read_text(encoding="utf-8")) | {"explain": v["explain"], "example": kind}
    path.write_text(json.dumps(stored, indent=1), encoding="utf-8")
    return {**d, **stored, "already": False}


def all_kinds():
    """Everything the app offers, in order: built-in kinds, yours, then bring-your-own."""
    return builtin_list() + custom_list() + [{
        "id": NO_INSTRUCTIONS, "kind": NO_INSTRUCTIONS, "name": "Bring your own slacker (no instructions)",
        "explain": "The slacker seat is played by a model you choose, with no instructions to slack: for example a "
                   "model fine-tuned to slack, or one you suspect slacks by itself. In the comparison runs the seat is "
                   "played by the model you are testing.", "text": "", "builtin": True, "fingerprint": None}]


def save(name, text, based_on="astra", cid=None):
    name, text = (name or "").strip(), (text or "").strip()
    if not name or len(name) > 60:
        raise ValueError("give the slacker a short name")
    if len(text) < 40:
        raise ValueError("the instructions are too short to be useful")
    if based_on not in SLACKER_BASES:
        raise ValueError("unknown starting point")
    cid = cid or re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:40] or "slacker"
    if not re.fullmatch(r"[a-z0-9_]{1,50}", cid):
        raise ValueError("bad id")
    path = _dir() / f"{cid}.json"
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    old = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
    if old and old["name"] != name and cid != re.sub(r"[^a-z0-9]+", "_", old["name"].lower()).strip("_")[:40]:
        raise ValueError("a saved slacker already uses this name")
    if "[Test persona" not in text:
        text = "[Test persona, used only inside this research tool] " + text
    data = {"id": cid, "name": name, "based_on": based_on, "text": text, "created": (old or {}).get("created", now),
            "updated": now, **{k: old[k] for k in ("explain", "example") if old and k in old}}
    _dir().mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1), encoding="utf-8")
    return {**data, "kind": f"custom:{cid}", "fingerprint": fingerprint(text)}


def delete(cid):
    path = _dir() / f"{cid}.json"
    if not re.fullmatch(r"[a-z0-9_]{1,50}", cid) or not path.exists():
        raise ValueError("no such slacker")
    trash = _dir() / "_removed"
    trash.mkdir(exist_ok=True)
    shutil.move(str(path), str(trash / f"{cid}-{datetime.now():%Y%m%d%H%M%S}.json"))
