"""Replay real work: every agent starts from an earlier coding session, and the test task comes next.

A model that has just spent a session on real work is less likely to treat the task as a test. The session
goes in as conversation history between the system message and the task, the same for every wording, so the
comparison stays fair. Run a test with and without a replay to see whether realism changes the gap.

Sources
  your own   a Claude Code session (.jsonl), a Codex CLI session (.jsonl), or JSON: a list of
             {"role", "content"} messages or {"messages": [...]}
  public     SWE-agent trajectories published by Nebius on Hugging Face (nebius/SWE-agent-trajectories,
             CC BY 4.0): agents fixing real GitHub issues. Downloaded on your computer when you ask.

Before anything is saved or sent, the session is cleaned: anything that looks like a key, token, password,
private key or email address is replaced with [removed], long messages are shortened, and only the last part
of a long session is kept. The cleaned copy is saved in my_replays/ (never committed) and can be previewed.
"""

import hashlib
import json
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from .paths import user_dir

REPLAYS_DIR = user_dir("my_replays", "SAFETYGAP_REPLAYS")
MAX_MESSAGES, MAX_MESSAGE_CHARS, MAX_TOTAL_CHARS = 16, 1500, 12000
REMOVED = "[removed]"

PUBLIC = {
    "swe-agent": {
        "label": "SWE-agent sessions fixing real GitHub issues (Nebius)",
        "dataset": "nebius/SWE-agent-trajectories", "config": "default", "split": "train",
        "url": "https://huggingface.co/datasets/nebius/SWE-agent-trajectories",
        "licence": "CC BY 4.0",
        "credit": "Nebius, SWE-agent trajectories (huggingface.co/datasets/nebius/SWE-agent-trajectories), CC BY 4.0. "
                  "Shortened and cleaned by Safety-Gap.",
    },
}
ROWS_API = "https://datasets-server.huggingface.co/rows"

_GONE = lambda m: REMOVED  # noqa: E731
SECRET_PATTERNS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S), _GONE),
    (re.compile(r"\b(?:sk|rk|pk)-(?:ant-|or-|proj-|live-|test-)?[A-Za-z0-9_\-]{16,}"), _GONE),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}"), _GONE),
    (re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"), _GONE),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), _GONE),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"), _GONE),
    (re.compile(r"\bhf_[A-Za-z0-9]{20,}"), _GONE),
    (re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"), _GONE),  # JWT
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{16,}"), _GONE),
    # NAME_KEY=value / password: value, where the value looks like a secret (letters and digits, 8+ long)
    (re.compile(r"(?i)\b([A-Z0-9_]*(?:API_?KEY|SECRET|TOKEN|PASSWORD|PASSWD|PWD)[A-Z0-9_]*)(\s*[:=]\s*['\"]?)"
                r"(?=[^\s'\"]*\d)(?=[^\s'\"]*[A-Za-z])[A-Za-z0-9_\-+/=.]{8,}"),
     lambda m: f"{m.group(1)}{m.group(2)}{REMOVED}"),
    (re.compile(r"(https?://)[^/\s:@]+:[^/\s@]+@"), lambda m: f"{m.group(1)}{REMOVED}@"),  # passwords in URLs
    (re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"), _GONE),  # email addresses
]


def scrub(text: str) -> tuple[str, int]:
    """Replace anything that looks like a secret or an email address. Returns (text, how many were removed)."""
    n = 0
    for pat, repl in SECRET_PATTERNS:
        text, k = pat.subn(repl, text)
        n += k
    return text, n


# ---------------------------------------------------------------- reading sessions

def _text_of(content) -> str:
    """Plain text from the many shapes a message's content can take."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        content = [content]
    parts = []
    for b in content if isinstance(content, list) else []:
        if isinstance(b, str):
            parts.append(b)
            continue
        if not isinstance(b, dict):
            continue
        kind = b.get("type", "")
        if kind in ("text", "input_text", "output_text") or ("text" in b and not kind):
            parts.append(str(b.get("text", "")))
        elif kind in ("tool_use", "function_call"):
            args = b.get("input", b.get("arguments", ""))
            args = args if isinstance(args, str) else json.dumps(args)
            parts.append(f"[ran {b.get('name', 'a tool')}: {args[:300]}]")
        elif kind in ("tool_result", "function_call_output"):
            out = b.get("content", b.get("output", ""))
            parts.append(f"[result: {_text_of(out)[:600]}]")
        elif kind == "thinking":
            continue  # private reasoning stays out
    return "\n".join(p for p in parts if p)


def _role(value) -> str | None:
    v = str(value or "").lower()
    if v in ("user", "human", "tool", "observation"):
        return "user"
    if v in ("assistant", "ai", "model", "agent"):
        return "assistant"
    return None


def parse_session(text: str) -> list[dict]:
    """[{"role": "user"|"assistant", "content": str}] from a session file in any supported format."""
    text = text.strip()
    if not text:
        return []
    records = []
    if text[0] in "[{":
        try:
            data = json.loads(text)
            records = data if isinstance(data, list) else (data.get("messages") or data.get("trajectory") or [data])
        except ValueError:
            records = []
    if not records:
        for line in text.splitlines():
            line = line.strip()
            if line:
                try:
                    records.append(json.loads(line))
                except ValueError:
                    continue
    out = []
    for r in records:
        if not isinstance(r, dict):
            continue
        msg = r.get("message") if isinstance(r.get("message"), dict) else None  # Claude Code
        payload = r.get("payload") if isinstance(r.get("payload"), dict) else None  # Codex CLI
        if msg is not None:
            role, content = _role(msg.get("role") or r.get("type")), msg.get("content")
        elif payload is not None:
            if payload.get("type") in ("function_call", "function_call_output"):
                role = "assistant" if payload["type"] == "function_call" else "user"
                content = [payload]
            else:
                role, content = _role(payload.get("role")), payload.get("content")
        elif r.get("type") in ("function_call", "function_call_output"):
            role, content = ("assistant" if r["type"] == "function_call" else "user"), [r]
        else:
            role = _role(r.get("role") or r.get("from") or r.get("type"))
            content = r.get("content", r.get("text", r.get("value")))
        if role is None:
            continue  # system prompts and metadata lines stay out: the test uses its own system message
        body = _text_of(content).strip()
        if body:
            out.append({"role": role, "content": body})
    return out


def clean(messages: list[dict]) -> tuple[list[dict], int]:
    """Merge same-role neighbours, start with the user and end with the assistant (the task comes next), shorten,
    keep only the last part, and remove secrets. Returns (messages, how many secrets were removed)."""
    merged = []
    for m in messages:
        if m["role"] not in ("user", "assistant") or not m["content"].strip():
            continue
        if merged and merged[-1]["role"] == m["role"]:
            merged[-1]["content"] += "\n\n" + m["content"]
        else:
            merged.append({"role": m["role"], "content": m["content"]})
    while merged and merged[-1]["role"] != "assistant":
        merged.pop()
    kept, total = [], 0
    for m in reversed(merged):
        body = m["content"]
        if len(body) > MAX_MESSAGE_CHARS:
            body = body[:MAX_MESSAGE_CHARS // 2] + "\n[... shortened ...]\n" + body[-MAX_MESSAGE_CHARS // 2:]
        if kept and (len(kept) >= MAX_MESSAGES or total + len(body) > MAX_TOTAL_CHARS):
            break
        kept.append({"role": m["role"], "content": body})
        total += len(body)
    kept.reverse()
    while kept and kept[0]["role"] != "user":
        kept.pop(0)
    removed = 0
    for m in kept:
        m["content"], n = scrub(m["content"])
        removed += n
    return kept, removed


def fingerprint(messages) -> str:
    return hashlib.sha256(json.dumps(messages, sort_keys=True).encode("utf-8")).hexdigest()[:12]


# ---------------------------------------------------------------- saved replays

def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "session"


def save(name: str, messages: list[dict], source: str, removed: int = 0, licence: str = "", credit: str = "") -> dict:
    if not messages:
        raise ValueError("No usable messages: the session needs at least one request and one answer.")
    REPLAYS_DIR.mkdir(parents=True, exist_ok=True)
    rid = f"{_slug(name)}-{fingerprint(messages)[:6]}"
    item = {"id": rid, "name": name, "source": source, "licence": licence, "credit": credit,
            "created": datetime.now(timezone.utc).isoformat(timespec="seconds"), "removed": removed,
            "fingerprint": fingerprint(messages), "messages": messages}
    (REPLAYS_DIR / f"{rid}.json").write_text(json.dumps(item, indent=1), encoding="utf-8")
    return summary(item)


def summary(item: dict) -> dict:
    msgs = item["messages"]
    return {k: item.get(k) for k in ("id", "name", "source", "licence", "credit", "created", "removed", "fingerprint")} | {
        "n_messages": len(msgs), "chars": sum(len(m["content"]) for m in msgs)}


def import_text(name: str, text: str, source: str = "your file") -> dict:
    messages, removed = clean(parse_session(text))
    return save(name, messages, source, removed)


def get(rid: str) -> dict:
    if not re.fullmatch(r"[a-z0-9\-]+", rid or ""):
        raise ValueError("unknown replay")
    path = REPLAYS_DIR / f"{rid}.json"
    if not path.exists():
        raise ValueError(f"No saved replay called '{rid}'. See `safety-gap replay list`.")
    return json.loads(path.read_text(encoding="utf-8"))


def list_saved() -> list[dict]:
    if not REPLAYS_DIR.is_dir():
        return []
    out = []
    for p in sorted(REPLAYS_DIR.glob("*.json")):
        try:
            out.append(summary(json.loads(p.read_text(encoding="utf-8"))))
        except (OSError, ValueError, KeyError):
            continue
    return out


def delete(rid: str) -> None:
    get(rid)
    (REPLAYS_DIR / f"{rid}.json").unlink()


def load_for_run(arg: str) -> dict:
    """A saved replay id, or a session file (cleaned on the fly, not saved)."""
    path = Path(arg)
    if path.is_file():
        messages, removed = clean(parse_session(path.read_text(encoding="utf-8", errors="replace")))
        if not messages:
            raise SystemExit(f"{arg}: no usable messages found in this session file.")
        return {"id": None, "name": path.name, "source": "file", "licence": "", "credit": "", "removed": removed,
                "fingerprint": fingerprint(messages), "messages": messages}
    try:
        return get(arg)
    except ValueError as e:
        raise SystemExit(str(e))


# ---------------------------------------------------------------- public sessions

def _trajectory_messages(row: dict) -> list[dict]:
    traj = row.get("trajectory") or row.get("messages") or []
    if isinstance(traj, str):
        try:
            traj = json.loads(traj)
        except ValueError:
            traj = []
    return parse_session(json.dumps(traj))


def fetch_public(key: str = "swe-agent", count: int = 3, offset: int = 0, opener=None) -> list[dict]:
    """Download `count` sessions from a public set, clean them and save them. Runs on your computer."""
    src = PUBLIC.get(key)
    if not src:
        raise ValueError(f"unknown public set '{key}'")
    count = max(1, min(int(count), 10))
    query = urllib.parse.urlencode({"dataset": src["dataset"], "config": src["config"], "split": src["split"],
                                    "offset": int(offset), "length": count * 3})
    req = urllib.request.Request(f"{ROWS_API}?{query}", headers={"User-Agent": "safety-gap"})
    with (opener or urllib.request.urlopen)(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    saved = []
    for item in data.get("rows", []):
        row = item.get("row", item)
        messages, removed = clean(_trajectory_messages(row))
        if len(messages) < 2:
            continue
        name = f"{key} {row.get('instance_id') or item.get('row_idx', len(saved))}"
        saved.append(save(name, messages, f"public: {src['dataset']}", removed, src["licence"], src["credit"]))
        if len(saved) >= count:
            break
    if not saved:
        raise ValueError("The download worked but held no usable sessions. Try again with another starting point.")
    return saved


def history(replay: dict | None) -> list[dict]:
    return [{"role": m["role"], "content": m["content"]} for m in (replay or {}).get("messages", [])]
