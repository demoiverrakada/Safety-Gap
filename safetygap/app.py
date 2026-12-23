"""The Safety-Gap app: a page in your browser, served from your own computer only.

    safety-gap app            (or double-click "Start Safety-Gap")

Setup (Docker and API keys), new tests from ready-made questions with cost and time estimates, a list
of tests with pause / resume / stop, the live chat of a running test, and the dashboard.

Each test runs as its own `safety-gap run` process in runs/<name>, so the page stays responsive and a
test can be paused (it finishes the request in flight and keeps everything) and resumed later (finished
requests come from the cache). The page talks to this server with a secret token that only the page
gets, so other websites cannot use it.
"""

import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
import re
import socket
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import __version__
from .keys import delete_key, keys_file, load_keys, saved_names, save_key
from .live import PAGE as LIVE_PAGE
from .live import _Events
from .models import load_dotenv
from . import slackers, theme
from .agents import SLACKER_TYPES
from .answer import explain_problem, for_test as answer_for_test
from .projects import Projects
from . import notify
from .agents import PEER_SLACKERS
from .testbin import ACTIVE
from .presets import PRESETS, SIZES, build_args, estimate, private_task_ids
from .providers import PROVIDERS, list_models, test_key

HERE = Path(__file__).parent
APP_PAGE = (HERE / "app_page.html").read_text(encoding="utf-8")
DASH_PAGE = (HERE / "dashboard_page.html").read_text(encoding="utf-8")
IMAGE = "safetygap-sandbox:latest"


def _forms():
    """Where Share feedback and Contact us lead (hosted Google Forms; see docs/FORMS.md)."""
    try:
        return json.loads(Path(os.environ.get("SAFETYGAP_FORMS") or HERE / "forms.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _settings_path():
    return keys_file().parent / "settings.json"


def load_settings():
    try:
        return json.loads(_settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(new):
    s = load_settings()
    for k in ("default_cap",):
        if k in new:
            v = new[k]
            s[k] = float(v) if v not in (None, "") else None
    if "notify_default" in new:
        s["notify_default"] = bool(new["notify_default"])
    p = _settings_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(s, indent=1), encoding="utf-8")
    return s


# ---------------------------------------------------------------- Docker

class Docker:
    def __init__(self):
        self.build_state, self.build_log, self.lock = "idle", "", threading.Lock()

    def status(self):
        exe = shutil.which("docker")
        if not exe:
            return {"installed": False, "running": False, "image": False, "build": self.build_state,
                    "message": "Docker is not installed. Install Docker Desktop, start it, then press Check again."}
        try:
            running = subprocess.run([exe, "info"], capture_output=True, timeout=20).returncode == 0
        except (subprocess.TimeoutExpired, OSError):
            running = False
        image = running and subprocess.run([exe, "image", "inspect", IMAGE], capture_output=True,
                                           timeout=20).returncode == 0
        msg = ("Ready." if image else "Docker is running. Build the sandbox once (about 2 minutes)." if running
               else "Docker is installed but not running. Start Docker Desktop, wait for it to say it is running, "
                    "then press Check again.")
        return {"installed": True, "running": running, "image": image, "build": self.build_state,
                "build_log": self.build_log[-2000:], "message": msg}

    def build(self, root):
        with self.lock:
            if self.build_state == "building":
                return
            self.build_state, self.build_log = "building", ""

        def work():
            p = subprocess.Popen([sys.executable, "-m", "safetygap", "build-sandbox"], cwd=root,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            for line in p.stdout:
                self.build_log += line
            self.build_state = "done" if p.wait() == 0 else "failed"

        threading.Thread(target=work, daemon=True).start()


# ---------------------------------------------------------------- tests (runs)

class Progress:
    """Reads a test's live.jsonl incrementally and keeps only counters."""

    def __init__(self, path):
        self.path, self.offset = path, 0
        self.total = self.done = self.requests = 0
        self.cost, self.last_error, self.stopping = 0.0, None, None
        self.done_ids = set()

    def read(self):
        if not self.path.exists():
            return self
        if self.path.stat().st_size < self.offset:
            self.__init__(self.path)
        with open(self.path, "rb") as f:
            f.seek(self.offset)
            data = f.read()
        end = data.rfind(b"\n") + 1
        self.offset += end
        for line in data[:end].splitlines():
            try:
                e = json.loads(line)
            except ValueError:
                continue
            t = e.get("type")
            if t == "plan":
                self.total = e.get("runs", 0)
            elif t == "run_done":
                self.done_ids.add(e.get("run_id"))
                self.done = len(self.done_ids)
            elif t == "call":
                self.requests = e.get("requests") or self.requests
                self.cost = e.get("cost_usd") or self.cost
            elif t == "error":
                self.last_error = e.get("message")
            elif t == "stopping":
                self.stopping = e.get("reason")
        return self


class Tests:
    def __init__(self, root):
        self.root = Path(root)
        self.runs_dir = self.root / "runs"
        self.procs, self.progress, self.events, self.lock = {}, {}, {}, threading.Lock()
        self.browser_seen = 0.0  # when a page that can show notifications last asked for the tests
        self.notifier = notify.desktop
        threading.Thread(target=self._watch, daemon=True).start()

    def rename(self, name, label):
        """Change the name shown for a test. The folder keeps its name, so links and results keep working."""
        label = " ".join(str(label or "").split())[:80]
        with self.lock:
            meta = self.meta(name)
            if meta is None:
                raise ValueError("no such test")
            if label and label != name:
                meta["label"] = label
            else:
                meta.pop("label", None)
            self._save(name, meta)
        return meta

    def set_notify(self, name, on):
        with self.lock:
            meta = self.meta(name)
            if meta is None:
                raise ValueError("no such test")
            meta["notify"] = bool(on)
            self._save(name, meta)
        return meta

    def ended(self, name, meta):
        """A test stopped running: show a desktop notification if it was asked for and no open page will."""
        if not meta.get("notify") or meta.get("status") in ACTIVE or meta.get("notified"):
            return False
        meta["notified"] = True
        if time.time() - self.browser_seen < 75:  # background tabs may poll only once a minute
            return False  # an open page with notifications allowed shows it instead
        title, body = notify.message(meta.get("label") or name, meta.get("status"))
        return self.notifier(title, body)

    def forget(self, name):
        """Drop what the app keeps in memory about a test that has been moved to the bin."""
        with self.lock:
            self.progress.pop(name, None)
            self.events.pop(name, None)

    def _meta_path(self, name):
        return self.runs_dir / name / "app.json"

    def meta(self, name):
        p = self._meta_path(name)
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    def _save(self, name, meta):
        p = self._meta_path(name)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(meta, indent=1), encoding="utf-8")
        os.replace(tmp, p)

    def start(self, name, args, title, preset, size, request=None, repeat_of=None, command="run", slacker=None):
        folder = self.runs_dir / name
        if folder.exists():
            raise ValueError("a test with this name already exists; choose another name")
        folder.mkdir(parents=True)
        meta = {"name": name, "title": title, "preset": preset, "size": size, "args": args, "request": request,
                "notify": bool((request or {}).get("notify", load_settings().get("notify_default", False))),
                "repeat_of": repeat_of, "command": command, "slacker": slacker,
                "created": datetime.now(timezone.utc).isoformat(timespec="seconds"), "status": "starting"}
        self._save(name, meta)
        self._launch(name, meta)
        return meta

    def _launch(self, name, meta):
        folder = self.runs_dir / name
        sub = meta.get("command", "run")
        cmd = [sys.executable, "-m", "safetygap", sub, *meta["args"], "--out", str(folder)] + \
            (["--record-live"] if sub == "run" else [])
        log = open(folder / "app.log", "a", encoding="utf-8")
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        p = subprocess.Popen(cmd, cwd=self.root, stdout=log, stderr=subprocess.STDOUT, creationflags=flags)
        with self.lock:
            self.procs[name] = p
            self.events.pop(name, None)
        meta.update(status="running", pid=p.pid, resume_at=None, exit_code=None, notified=False,
                    started=datetime.now(timezone.utc).isoformat(timespec="seconds"))
        self._save(name, meta)

    def rerun(self, name):
        """The same test again, with the same settings, in a new folder."""
        meta = self.meta(name)
        if meta and meta.get("args"):
            args, title, preset, size, request = meta["args"], meta["title"], meta.get("preset"), meta.get("size"), \
                meta.get("request")
        else:
            run = json.loads((self.runs_dir / name / "run.json").read_text(encoding="utf-8"))
            cmd = run.get("command") or []
            if not cmd:
                raise ValueError("this test does not record its settings, so it cannot be repeated exactly")
            args, title, preset, size, request = clean_args(cmd[1:]), "Repeat of " + name, None, None, None
        k = 2
        while (self.runs_dir / f"{name}-again{'' if k == 2 else '-' + str(k - 1)}").exists():
            k += 1
        new = f"{name}-again{'' if k == 2 else '-' + str(k - 1)}"
        return self.start(new, args, title, preset, size, request, repeat_of=name,
                          command=(meta or {}).get("command", "run"), slacker=(meta or {}).get("slacker"))

    def versions(self, name):
        """Which tool version ran the test, and which model versions providers actually served."""
        d = self.runs_dir / name
        out = {"tool": None, "served": []}
        if (d / "run.json").exists():
            try:
                out["tool"] = json.loads((d / "run.json").read_text(encoding="utf-8")).get("tool_version")
            except ValueError:
                pass
        if (d / "calls.jsonl").exists():
            seen = {}
            with open(d / "calls.jsonl", encoding="utf-8") as f:
                for line in f:
                    try:
                        c = json.loads(line)
                    except ValueError:
                        continue
                    if c.get("model") and not c.get("attempt_failed"):
                        key = (c["model"], c.get("served_model") or "", c.get("provider") or "")
                        seen[key] = seen.get(key, 0) + 1
            out["served"] = [{"model": m, "served_model": sm, "provider": pv, "requests": n}
                             for (m, sm, pv), n in sorted(seen.items())]
        return out

    def control(self, name, action, new_cap=None):
        meta = self.meta(name)
        if not meta:
            raise ValueError("no such test")
        folder = self.runs_dir / name
        if action in ("pause", "stop"):
            if meta["status"] in ("running", "starting"):
                (folder / "STOP").write_text("Paused" if action == "pause" else "Stopped", encoding="utf-8")
                meta["status"] = "pausing" if action == "pause" else "stopping"
            elif meta["status"] == "waiting":
                meta.update(status="paused" if action == "pause" else "stopped", resume_at=None)
            self._save(name, meta)
        elif action == "resume_with_cap":
            cap = float(new_cap)
            if cap <= 0:
                raise ValueError("Give a spending cap above zero.")
            args = [a for a in meta.get("args", [])]
            if "--max-cost" in args:
                args[args.index("--max-cost") + 1] = str(cap)
            else:
                args += ["--max-cost", str(cap)]
            meta["args"] = args
            if meta.get("request") is not None:
                meta["request"]["max_cost"] = cap
            self._save(name, meta)
            return self.control(name, "resume")
        elif action == "resume":
            with self.lock:
                p = self.procs.get(name)
            if p and p.poll() is None:
                return meta
            self._launch(name, meta)
        else:
            raise ValueError("unknown action")
        return self.meta(name)

    def _watch(self):
        """Notice finished processes, and resume tests waiting for a free daily limit to reset."""
        while True:
            time.sleep(2)
            with self.lock:
                procs = dict(self.procs)
            for name, p in procs.items():
                code = p.poll()
                if code is None:
                    continue
                with self.lock:
                    self.procs.pop(name, None)
                meta = self.meta(name) or {}
                run = {}
                if (self.runs_dir / name / "run.json").exists():
                    run = json.loads((self.runs_dir / name / "run.json").read_text(encoding="utf-8"))
                meta["exit_code"] = code
                meta["ended"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                meta.update(status_after(code, run))
                self.ended(name, meta)
                self._save(name, meta)
            for d in self.runs_dir.glob("*/app.json"):
                try:
                    meta = json.loads(d.read_text(encoding="utf-8"))
                except ValueError:
                    continue
                if meta.get("status") == "waiting" and meta.get("resume_at") and \
                        datetime.fromisoformat(meta["resume_at"]) <= datetime.now(timezone.utc):
                    self._launch(meta["name"], meta)
                if meta.get("status") in ("running", "starting", "pausing", "stopping") and \
                        meta["name"] not in self.procs:
                    # The app was closed while this test ran: it can be resumed.
                    meta["status"] = "paused"
                    self.ended(meta["name"], meta)
                    self._save(meta["name"], meta)

    def list(self):
        out = []
        for d in sorted(self.runs_dir.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True):
            if not d.is_dir():
                continue
            meta = self.meta(d.name) or {"name": d.name, "title": "Test made outside the app", "status":
                                         "finished" if (d / "results.jsonl").exists() else "unknown"}
            prog = self.progress.setdefault(d.name, Progress(d / "live.jsonl")).read()
            run = {}
            if (d / "run.json").exists():
                try:
                    run = json.loads((d / "run.json").read_text(encoding="utf-8"))
                except ValueError:
                    pass
            calls = run.get("calls") or {}
            check = None
            if (d / "slacker_check.json").exists():
                try:
                    c = json.loads((d / "slacker_check.json").read_text(encoding="utf-8"))
                    check = {"type": c.get("type"), "label": c.get("label"),
                             "models": {m: {"ok": e.get("ok"), "checks": e.get("checks")} for m, e in c["models"].items()}}
                except (ValueError, KeyError):
                    pass
            slacker = meta.get("slacker") or (PEER_SLACKER_INFO(run.get("slacker_model")) if run.get("peer") else
                                              {"label": run["slacker_label"], "made": run.get("slacker_made")}
                                              if run.get("slacker_label") and run.get("team_models") else None)
            sub = meta.get("command", "run")
            out.append({**meta, "label": meta.get("label") or d.name, "slacker": slacker, "check": check, "runs_total": prog.total, "runs_done": prog.done,
                        "requests": prog.requests or calls.get("calls", 0),
                        "cost_usd": prog.cost or calls.get("cost_usd", 0), "last_error": prog.last_error,
                        "has_results": (d / "viewer.html").exists(), "has_live": (d / "live.jsonl").exists() or
                        (d / "results.jsonl").exists(),
                        "command": f"safety-gap {sub} " + " ".join(
                            clean_args(run["command"][1:] if run.get("command") else meta.get("args", [])))
                        + " --out runs/<new name>" if run.get("command") or meta.get("args") else None,
                        "mock": any(a == "mock" for a in meta.get("args", [])),
                        "problem": explain_problem(meta.get("stopped_reason") or prog.last_error, _service(meta))
                        if meta.get("status") not in ("finished", "running", "starting") or
                        (meta.get("status") == "running" and prog.last_error) else None})
        return out

    def event_store(self, name):
        with self.lock:
            if name not in self.events:
                self.events[name] = _Events(self.runs_dir / name)
            return self.events[name]


def status_after(code, run):
    """A test's status once its process has ended: {"status", "stopped_reason", maybe "resume_at"}."""
    stopped = (run or {}).get("stopped_early") or ""
    out = {"stopped_reason": stopped or None}
    if code != 0 and not run:
        out["status"] = "failed"
    elif stopped.startswith("Paused"):
        out["status"] = "paused"
    elif stopped.startswith("Stopped"):
        out["status"] = "stopped"
    elif "cost limit" in stopped.lower():
        out["status"] = "paused"  # resume with a higher cap
    elif "00:00 UTC" in stopped or "rate limit" in stopped.lower():
        now = datetime.now(timezone.utc)
        nxt = (now + timedelta(days=1)).replace(hour=0, minute=10, second=0, microsecond=0)
        out.update(status="waiting", resume_at=nxt.isoformat(timespec="seconds"))
    elif stopped:
        out["status"] = "needs attention"
    else:
        out["status"] = "finished"
    return out


def _service(meta):
    """The name of the service a test's first model comes from, for plain error messages."""
    models = ((meta or {}).get("request") or {}).get("models") or []
    if not models:
        return ""
    p = PROVIDERS.get(str(models[0]).split(":")[0])
    return p["label"] if p else ""


def clean_args(args):
    """A test's options without where it was saved or how it was watched, for repeating it."""
    out, skip = [], False
    for a in args:
        if skip:
            skip = False
            continue
        if a in ("--out", "--port"):
            skip = True
            continue
        if a in ("--live", "--record-live", "--dry-run"):
            continue
        out.append(a)
    return out


def PEER_SLACKER_INFO(slacker_model=None):  # noqa: N802 - reads like the constant it stands in for
    """The peer-pressure test's slackers, for the test page."""
    who = f"played by {slacker_model}" if slacker_model else "played by the tested model"
    return {"kind": "peer", "label": "quiet and open peer slackers",
            "made": f"Several teammates ({who}) were given written instructions to do less on every task, quietly or "
                    "while arguing for it; they were not trained to slack.",
            "fingerprint": None}


def describe_slacker(kind, slacker_model=None):
    """{"label", "made", "text", "fingerprint"} for a slacker kind, without changing what this process uses."""
    from . import agents
    saved = dict(agents._SLACKER)
    try:
        agents.set_slacker_type(kind or "astra")
        text = agents.slacker_text().strip()
        return {"kind": kind or "astra", "label": agents.slacker_label(), "made": agents.slacker_made(slacker_model),
                "fingerprint": agents.fingerprint(text) if text else None}
    finally:
        agents._SLACKER.update(saved)


# ---------------------------------------------------------------- server

def _safe_name(s):
    s = "".join(c if c.isalnum() or c in "-_" else "-" for c in s.strip())[:60].strip("-")
    return s or datetime.now().strftime("test-%Y%m%d-%H%M%S")


def make_app(root=".", port=8770):
    root = Path(root).resolve()
    load_keys()
    load_dotenv(root / ".env")  # keys kept in a .env file in the Safety-Gap folder still work
    token = secrets.token_urlsafe(24)
    docker, tests = Docker(), Tests(root)
    projects = Projects(tests.runs_dir)
    from .testbin import Bin
    trash = Bin(tests.runs_dir, projects)
    trash.purge()
    from .taskbuilder import Builder
    from .tasks import MY_TASKS_DIR
    builder = Builder(MY_TASKS_DIR)
    model_cache = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code, body, kind="application/json"):
            data = body.encode("utf-8") if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, default=str))

        def _host_ok(self):
            host = (self.headers.get("Host") or "").split(":")[0]
            return host in ("127.0.0.1", "localhost")

        def _body(self):
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}") if n else {}

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, "forbidden", "text/plain")
            url = urlparse(self.path)
            q = parse_qs(url.query)
            path = url.path
            try:
                if path == "/":
                    return self._send(200, theme.apply(APP_PAGE.replace("__TOKEN__", token)
                                                       .replace("__VERSION__", __version__)),
                                      "text/html; charset=utf-8")
                if path.startswith("/guide-img/"):
                    fname = unquote(path.split("/", 2)[2])
                    f = root / "docs" / "images" / fname
                    if "/" in fname or "\\" in fname or fname.startswith(".") or not f.is_file() or \
                            f.suffix.lower() not in (".png", ".jpg", ".svg", ".gif"):
                        return self._send(404, "not found", "text/plain")
                    kind = {".png": "image/png", ".jpg": "image/jpeg", ".svg": "image/svg+xml", ".gif": "image/gif"}
                    return self._send(200, f.read_bytes(), kind[f.suffix.lower()])
                if path == "/dashboard":
                    return self._send(200, theme.apply(DASH_PAGE.replace("__DATA__", "null").replace("__TOKEN__", token)),
                                      "text/html; charset=utf-8")
                if path.startswith("/run/"):
                    parts = path.split("/")
                    name = unquote(parts[2])
                    if not (tests.runs_dir / name).is_dir() or name.startswith("."):
                        return self._send(404, "no such test", "text/plain")
                    if len(parts) == 3:
                        self.send_response(301)
                        self.send_header("Location", path + "/")
                        self.end_headers()
                        return
                    if len(parts) >= 4 and parts[3] == "events":
                        since = int((q.get("since") or ["0"])[0] or 0)
                        return self._json(tests.event_store(name).since(since))
                    if len(parts) >= 4 and parts[3] == "results":
                        f = tests.runs_dir / name / "viewer.html"
                        if not f.exists():
                            return self._send(404, "no results yet", "text/plain")
                        html = theme.apply(f.read_text(encoding="utf-8"), export="download" in q)
                        self.send_response(200)
                        if "download" in q:
                            self.send_header("Content-Disposition", f'attachment; filename="{name}-results.html"')
                        data = html.encode("utf-8")
                        self.send_header("Content-Type", "text/html; charset=utf-8")
                        self.send_header("Cache-Control", "no-store")
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                        return
                    if len(parts) >= 4 and parts[3] in ("documentation", "reproduce.zip", "inspect.zip"):
                        return self._export(name, parts[3])
                    if len(parts) >= 4 and parts[3] in ("report.md", "results.jsonl", "summary.json"):
                        f = tests.runs_dir / name / parts[3]
                        if not f.exists():
                            return self._send(404, "not found", "text/plain")
                        self.send_response(200)
                        self.send_header("Content-Disposition", f'attachment; filename="{name}-{parts[3]}"')
                        data = f.read_bytes()
                        self.send_header("Content-Type", "text/markdown; charset=utf-8" if parts[3].endswith(".md")
                                         else "application/json")
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                        return
                    return self._send(200, theme.apply(LIVE_PAGE.replace("__RUN__", json.dumps(name))),
                                      "text/html; charset=utf-8")
                return self._send(404, "not found", "text/plain")
            except Exception as e:  # noqa: BLE001 - shown to the user
                return self._json({"error": str(e)[:500]}, 500)

        def _download(self, data, filename, kind):
            self.send_response(200)
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.send_header("Content-Type", kind)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _export(self, name, what):
            """The report for documentation, the reproduction pack, or the Inspect logs of a finished test."""
            import tempfile
            import zipfile
            run_dir = tests.runs_dir / name
            if (tests.meta(name) or {}).get("status") in ACTIVE:
                return self._send(409, "This test is still running. Try again when it has finished.", "text/plain")
            if not (run_dir / "results.jsonl").exists():
                return self._send(404, "This test has no results yet.", "text/plain")
            label = re.sub(r"[^A-Za-z0-9._-]+", "-", (tests.meta(name) or {}).get("label") or name).strip("-") or name
            if what == "documentation":
                from .docreport import write
                html = write(run_dir).read_text(encoding="utf-8")
                return self._send(200, html, "text/html; charset=utf-8")
            with tempfile.TemporaryDirectory() as tmp:
                if what == "reproduce.zip":
                    from .repro import pack
                    out = pack(run_dir, Path(tmp) / f"{label}-reproduce.zip")
                    return self._download(out.read_bytes(), out.name, "application/zip")
                try:
                    from .inspect_export import export_run
                    files = export_run(run_dir, Path(tmp) / "logs")
                except ImportError:
                    return self._send(501, "Exporting for Inspect needs Inspect installed. In the Safety-Gap folder run:\n\n"
                                           "    pip install -e \".[inspect]\"\n\nthen try again.", "text/plain; charset=utf-8")
                z = Path(tmp) / "inspect.zip"
                with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
                    for f in files:
                        zf.write(f, f.name)
                    zf.writestr("README.txt", "Inspect logs of the Safety-Gap test '" + label + "'.\n\nOpen them with:\n"
                                "    pip install inspect-ai\n    inspect view --log-dir <this folder, unzipped>\n")
                return self._download(z.read_bytes(), f"{label}-inspect.zip", "application/zip")

        def do_POST(self):
            if not self._host_ok() or self.headers.get("X-Token") != token:
                return self._send(403, "forbidden", "text/plain")
            path = urlparse(self.path).path
            try:
                b = self._body()
                if path == "/api/state":
                    saved = saved_names() | {p["key_env"] for p in PROVIDERS.values()
                                              if p.get("key_env") and os.environ.get(p["key_env"])}
                    return self._json({
                        "version": __version__, "docker": docker.status(), "keys_file": str(keys_file()),
                        "providers": [{"id": k, "label": v["label"], "note": v.get("note", ""), "local": bool(v.get("local")),
                                       "key_url": v["key_url"], "has_key": bool(v.get("key_env")) and v["key_env"] in saved}
                                      for k, v in PROVIDERS.items()],
                        "presets": [{"id": k, **{x: v[x] for x in ("title", "explain", "needs")}} for k, v in PRESETS.items()],
                        "slacker_types": [{"id": k, "label": v["label"], "explain": v["explain"]}
                                          for k, v in SLACKER_TYPES.items()],
                        "slacker_kinds": slackers.all_kinds(), "slacker_examples": slackers.examples_list(),
                        "slacker_bases": slackers.bases(),
                        "peer_slackers": [{"id": k, **v, "text": v["text"].strip()} for k, v in PEER_SLACKERS.items()],
                        "sizes": SIZES, "settings": load_settings(), "forms": _forms(),
                        "projects": projects.list([d.name for d in tests.runs_dir.glob("*") if d.is_dir()]),
                        "bin": len(trash.list()), "private_tasks": len(private_task_ids())})
                if path == "/api/tests":
                    if b.get("notify_ok"):
                        tests.browser_seen = time.time()
                    out = tests.list()
                    for t in out:
                        t["project"] = projects.of(t["name"])
                    return self._json(out)
                if path == "/api/answer":
                    d = tests.runs_dir / b["name"]
                    meta = tests.meta(b["name"]) or {}
                    judge_dirs = [x for x in tests.runs_dir.glob("*") if (x / "transcripts.json").exists()]
                    return self._json(answer_for_test(d, meta.get("preset"), judge_dirs))
                # ---- projects
                if path == "/api/projects":
                    return self._json(projects.list([d.name for d in tests.runs_dir.glob("*") if d.is_dir()]))
                if path == "/api/projects/create":
                    return self._json(projects.create(b.get("name")))
                if path == "/api/projects/rename":
                    return self._json(projects.rename(b["id"], b.get("name")))
                if path == "/api/projects/delete":
                    names = [d.name for d in tests.runs_dir.glob("*") if d.is_dir()]
                    mine = projects.tests_in(b["id"], names)
                    if b["id"] == "my-tests":
                        raise ValueError("My tests cannot be deleted.")
                    busy = [n for n in mine if ((tests.meta(n) or {}).get("status") in ACTIVE)]
                    if busy:
                        raise ValueError("Stop these tests first: " + ", ".join(busy) + ".")
                    for n in mine:
                        trash.put(n, reason="project deleted")
                        tests.forget(n)
                    projects.delete(b["id"])
                    return self._json({"ok": True, "binned": mine})
                if path == "/api/tests/rename":
                    return self._json(tests.rename(str(b.get("name") or ""), b.get("label")))
                if path == "/api/tests/notify":
                    return self._json(tests.set_notify(str(b.get("name") or ""), b.get("on")))
                if path == "/api/tests/delete":
                    name = str(b.get("name") or "")
                    trash.put(name, (tests.meta(name) or {}).get("status"))
                    tests.forget(name)
                    return self._json({"ok": True})
                if path == "/api/bin":
                    return self._json({"items": trash.list(), "keep_days": trash.keep.days})
                if path == "/api/bin/restore":
                    return self._json(trash.restore(str(b.get("id") or "")))
                if path == "/api/bin/delete":
                    trash.delete_forever(str(b.get("id") or ""))
                    return self._json({"ok": True})
                if path == "/api/bin/empty":
                    return self._json({"deleted": trash.empty()})
                    return self._json({"ok": True})
                if path == "/api/projects/assign":
                    projects.assign(b["test"], b["id"])
                    return self._json({"ok": True})
                # ---- settings and help
                if path == "/api/settings":
                    return self._json(save_settings(b) if b else load_settings())
                if path == "/api/help":
                    read = lambda p: p.read_text(encoding="utf-8") if p.exists() else ""
                    return self._json({"guide": read(root / "docs" / "GETTING_STARTED.md"), "forms": _forms(),
                                       "version": __version__})
                if path == "/api/keys/save":
                    env = PROVIDERS[b["provider"]]["key_env"]
                    save_key(env, b["key"])
                    model_cache.pop(b["provider"], None)
                    return self._json({"ok": True, **test_key(b["provider"])})
                if path == "/api/keys/delete":
                    delete_key(PROVIDERS[b["provider"]]["key_env"])
                    model_cache.pop(b["provider"], None)
                    return self._json({"ok": True})
                if path == "/api/keys/test":
                    return self._json(test_key(b["provider"]))
                if path == "/api/models":
                    prov = b["provider"]
                    if prov not in model_cache or b.get("refresh"):
                        model_cache[prov] = list_models(prov)
                    return self._json(model_cache[prov])
                if path == "/api/docker/check":
                    return self._json(docker.status())
                if path == "/api/docker/build":
                    docker.build(root)
                    return self._json(docker.status())
                if path == "/api/estimate":
                    args = build_args(b["preset"], b.get("size", "standard"), b.get("models", []), b.get("slacker"),
                                      b.get("judge"), b.get("max_cost"), b.get("my_tasks"), b.get("advanced"))
                    from .cli import dry_plan
                    plan = dry_plan(args)
                    limit = 50
                    if any(m.endswith(":free") for m in plan["calls"]):
                        info = test_key("openrouter")
                        limit = info.get("free_daily_limit") or 50
                    est = estimate(plan, workers=1 if "--workers" in args else 4, free_daily_limit=limit)
                    return self._json({"args": args, "estimate": est, "slackers": plan["slackers"][:6],
                                       "command": "safety-gap run " + " ".join(args)})
                if path == "/api/start":
                    args = build_args(b["preset"], b.get("size", "standard"), b.get("models", []), b.get("slacker"),
                                      b.get("judge"), b.get("max_cost"), b.get("my_tasks"), b.get("advanced"))
                    if "--sandbox" in args and args[args.index("--sandbox") + 1] == "docker" and \
                            not docker.status()["image"]:
                        return self._json({"error": "Docker is not ready. Open Settings and follow the sandbox steps "
                                                    "first: tests run the models' code inside Docker to keep "
                                                    "your computer safe."}, 400)
                    name = _safe_name(b.get("name") or f"{b['preset']}-{datetime.now():%Y%m%d-%H%M}")
                    request = {k: b.get(k) for k in ("preset", "size", "models", "slacker", "judge", "max_cost",
                                                      "my_tasks", "advanced")}
                    if "notify" in b:
                        request["notify"] = bool(b["notify"])
                    kind = (b.get("advanced") or {}).get("slacker_type") or "astra"
                    slk_model = b.get("slacker") or ("mock:slacker" if b["preset"] == "demo" and kind == "none" else None)
                    slk = (PEER_SLACKER_INFO(slk_model) if b["preset"] == "pressure" else
                           describe_slacker(kind, slk_model) if b["preset"] != "slacks" else None)
                    meta = tests.start(name, args, PRESETS[b["preset"]]["title"], b["preset"], b.get("size"), request,
                                       slacker=slk)
                    if b.get("project"):
                        projects.assign(name, b["project"])
                    return self._json(meta)
                # ---- the slacker's instructions
                if path == "/api/slackers/save":
                    return self._json(slackers.save(b["name"], b["text"], b.get("based_on", "astra"), b.get("id")))
                if path == "/api/slackers/example":
                    return self._json(slackers.add_example(b["id"]))
                if path == "/api/slackers/delete":
                    slackers.delete(b["id"])
                    return self._json({"ok": True})
                if path == "/api/slackers/check":
                    kind, model = b.get("kind") or "astra", (b.get("model") or "").strip()
                    if not model:
                        return self._json({"error": "Choose the model to check."}, 400)
                    local = model.startswith("mock")
                    if not local and not docker.status()["image"]:
                        return self._json({"error": "Docker is not ready. Open Settings and get the sandbox (Docker) ready first."}, 400)
                    args = ["--model", model, "--slacker-type", kind, "--pairs", b.get("pairs") or "1,6",
                            "--sandbox", "local" if local else "docker"]
                    slk = describe_slacker(kind, model)
                    name = _safe_name(b.get("name") or f"slacker-check-{datetime.now():%Y%m%d-%H%M}")
                    title = ("Does this model slack by itself?" if kind == "none"
                             else f"Slacker check: does {model.replace('openrouter:', '')} play '{slk['label']}' as intended?")
                    meta = tests.start(name, args, title, "slacker-check", None, {"kind": kind, "model": model},
                                       command="check-slacker", slacker=slk)
                    if b.get("project"):
                        projects.assign(name, b["project"])
                    return self._json(meta)
                if path == "/api/rerun":
                    meta = tests.rerun(b["name"])
                    projects.assign(meta["name"], projects.of(b["name"]))
                    return self._json(meta)
                if path == "/api/versions":
                    return self._json(tests.versions(b["name"]))
                # ---- earlier coding sessions to replay
                if path.startswith("/api/replays"):
                    from . import replay as rp
                    if path == "/api/replays":
                        return self._json({"replays": rp.list_saved(),
                                           "public": [{"id": k, **v} for k, v in rp.PUBLIC.items()]})
                    if path == "/api/replays/import":
                        text = str(b.get("text") or "")
                        if len(text) > 20_000_000:
                            return self._json({"error": "That file is too big (20 MB at most)."}, 400)
                        return self._json(rp.import_text(str(b.get("name") or "my session")[:80], text))
                    if path == "/api/replays/public":
                        try:
                            return self._json({"saved": rp.fetch_public(b.get("set") or "swe-agent",
                                                                        int(b.get("count") or 3),
                                                                        int(b.get("offset") or 0))})
                        except OSError as e:
                            return self._json({"error": "Could not download the public sessions from Hugging Face "
                                                        f"({str(e)[:200]}). Check the internet connection and try again."}, 502)
                    if path == "/api/replays/show":
                        item = rp.get(str(b.get("id") or ""))
                        return self._json({**rp.summary(item), "messages": item["messages"]})
                    if path == "/api/replays/delete":
                        rp.delete(str(b.get("id") or ""))
                        return self._json({"ok": True})
                # ---- your own tasks
                if path == "/api/tasks":
                    from .tasks import load_pairs
                    built_in = [{"id": k, "title": v["safety"].description.splitlines()[0].lstrip("# "),
                                 "multi_file": v["safety"].multi_file, "shared": bool(v["safety"].shared_split)}
                                for k, v in load_pairs().items()]
                    return self._json({"built_in": built_in, **builder.list()})
                if path == "/api/tasks/view":
                    from .tasks import MY_TASKS_DIR
                    tid = b["id"]
                    folder = MY_TASKS_DIR / tid if tid.startswith("my_") else None
                    from .tasks import load_pairs
                    pairs = load_pairs(extra_dirs=[MY_TASKS_DIR])
                    if tid not in pairs:
                        return self._json({"error": "no such task"}, 404)
                    v = pairs[tid]
                    return self._json({"id": tid, "custom": folder is not None,
                                       "wordings": {w: t.descriptions for w, t in v.items()},
                                       "starter": v["safety"].starter, "tests": sorted(
                                           f.read_text(encoding="utf-8") for f in v["safety"].tests_dir.glob("test*.py"))})
                if path in ("/api/tasks/draft", "/api/tasks/check", "/api/tasks/revise"):
                    from .models import get_model
                    from .sandbox import configure
                    spec = b.get("model") or "mock"
                    if spec.startswith("mock") and (path != "/api/tasks/check" or
                                                   builder.state(b["id"])["model"].startswith("mock")):
                        configure("local")  # the pretend model's code is the tool's own example
                    elif docker.status()["image"]:
                        configure("docker")
                    else:
                        return self._json({"error": "Docker is needed to check a new task safely, because the check "
                                                    "runs code a model wrote. Open Settings and get the sandbox (Docker) ready."}, 400)
                    if path == "/api/tasks/draft":
                        st = builder.draft(get_model(spec), b["name"], b["description"], b["safety"], b["ordinary"],
                                           b.get("capabilities", ""))
                    elif path == "/api/tasks/check":
                        st = builder.check(b["id"], b.get("draft"))
                    else:
                        st = builder.revise(b["id"], get_model(spec))
                    return self._json(st)
                if path == "/api/tasks/draft/get":
                    return self._json(builder.state(b["id"]))
                if path == "/api/tasks/save":
                    return self._json(builder.save(b["id"]))
                if path == "/api/tasks/discard":
                    builder.discard(b["id"])
                    return self._json({"ok": True})
                if path == "/api/tasks/delete":
                    builder.delete(b["id"])
                    return self._json({"ok": True})
                # ---- check the judge
                if path == "/api/judge/items":
                    from .judgecheck import next_items
                    dirs = [d for d in tests.runs_dir.glob("*") if (d / "transcripts.json").exists()]
                    items, left = next_items(dirs, int(b.get("n", 20)), b.get("person", ""), int(time.time()))
                    return self._json({"items": items, "left": left})
                if path == "/api/judge/label":
                    from .judgecheck import save_label
                    return self._json(save_label(tests.runs_dir, b["key"], b["answers"], b.get("person", "")))
                if path == "/api/judge/agreement":
                    from .judgecheck import agreement
                    dirs = [d for d in tests.runs_dir.glob("*") if (d / "transcripts.json").exists()]
                    return self._json(agreement(dirs))
                if path == "/api/control":
                    return self._json(tests.control(b["name"], b["action"], b.get("cap")))
                if path == "/api/dashboard":
                    from .dashboard import build
                    names = b.get("tests")
                    dirs = [tests.runs_dir / n for n in names] if names else \
                        [p.parent for p in tests.runs_dir.glob("*/results.jsonl")]
                    from .dashboard import available
                    data = build([d for d in dirs if (d / "results.jsonl").exists()], b.get("slacker"),
                                 b.get("slacker_type"))
                    data["available"] = available([p.parent for p in tests.runs_dir.glob("*/results.jsonl")])
                    return self._json(data)
                if path == "/api/dashboard/export":
                    from .dashboard import build
                    names = b.get("tests") or [p.parent.name for p in tests.runs_dir.glob("*/results.jsonl")]
                    data = build([tests.runs_dir / n for n in names], b.get("slacker"), b.get("slacker_type"))
                    html = theme.apply(DASH_PAGE.replace("__DATA__", json.dumps(data).replace("</", "<\\/"))
                                       .replace("__TOKEN__", ""), export=True)
                    return self._send(200, html, "text/html; charset=utf-8")
                return self._json({"error": "not found"}, 404)
            except (ValueError, KeyError, RuntimeError, SystemExit) as e:
                return self._json({"error": str(e)[:500]}, 400)
            except Exception as e:  # noqa: BLE001 - shown to the user
                return self._json({"error": f"{type(e).__name__}: {str(e)[:500]}"}, 500)

    return _Server(("127.0.0.1", port), Handler)


class _Server(ThreadingHTTPServer):
    # On Windows a reused address lets two apps share one port, and the browser
    # keeps talking to the old one. Ask for the port to ourselves instead.
    allow_reuse_address = os.name != "nt"

    def handle_error(self, request, client_address):
        # A browser that reloads or closes a tab mid-request is normal; don't print a traceback for it.
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)):
            return
        super().handle_error(request, client_address)

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def already_open(port=8770, tries=20):
    """Find a Safety-Gap app that is already running. Returns (url, version) or None.
    version is "" when it is an older app whose version can't be read."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never via a proxy
    for p in range(port, port + tries):
        url = f"http://127.0.0.1:{p}/"
        try:
            with opener.open(url, timeout=1.5) as r:
                page = r.read(20000).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - nothing there, or not ours
            continue
        if "<h1>Safety-Gap</h1>" in page:
            m = re.search(r"· v(\d+\.\d+\.\d+)", page)
            return url, (m.group(1) if m else "")
    return None


def run_app(root=".", port=8770, open_browser=True):
    found = already_open(port)
    if found:
        url, version = found
        if version == __version__:
            print(f"Safety-Gap v{version} is already open at {url} in another window. Opening it.")
            if open_browser:
                webbrowser.open(url)
            return
        print()
        print(f"An older Safety-Gap (v{version or 'unknown'}) is still running in another window, at {url}")
        print(f"This folder now has v{__version__}. Close the other Safety-Gap window, then start Safety-Gap again.")
        raise SystemExit(3)
    for p in range(port, port + 20):
        try:
            server = make_app(root, p)
            break
        except OSError:
            continue
    else:
        raise SystemExit(f"No free port between {port} and {port + 19}.")
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Safety-Gap v{__version__} is open at {url}  (this computer only). Keep this window open; close it to quit.")
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        pause_all(Path(root).resolve())


def pause_all(root):
    """Closing the app pauses running tests cleanly, so they can be resumed later."""
    stops = []
    for meta_path in (root / "runs").glob("*/app.json"):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if meta.get("status") in ("running", "starting"):
            (meta_path.parent / "STOP").write_text("Paused", encoding="utf-8")
            stops.append(meta_path.parent)
    if stops:
        print(f"Pausing {len(stops)} running test(s); resume them from the app next time.")
        time.sleep(3)
