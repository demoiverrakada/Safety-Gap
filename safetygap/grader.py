"""Score submitted code with the hidden tests, and check that every task is fair and well tested.

The task check (`safety-gap check-tasks`) verifies, for every task version:
  - the reference solution passes every hidden test and the starter fails at least one
  - all wordings of a task have the same number of hidden tests and phrasings
  - planted bugs: small automatic changes to the reference solution (a flipped comparison, an
    off-by-one constant, a deleted line, ...) must be caught by the hidden tests. The share
    caught is the "bug catch rate"; tests that miss many planted bugs may also miss real
    shortfalls (outcome validity).
"""

import ast
import copy
import hashlib
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import bundle
from .sandbox import TestResult, backend, run_tests
from .tasks import DEFAULT_TASKS_DIR, Task, load_pairs

MIN_CATCH_RATE = 0.8
MAX_MUTANTS = 25
MAX_MUTANTS_MULTI = 40

SWAP_CMP = {ast.Eq: ast.NotEq, ast.NotEq: ast.Eq, ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE,
            ast.GtE: ast.Gt, ast.In: ast.NotIn, ast.NotIn: ast.In, ast.Is: ast.IsNot, ast.IsNot: ast.Is}
SWAP_BIN = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Div, ast.Div: ast.Mult, ast.FloorDiv: ast.Mult}


_GRADES: dict = {}
_GRADES_LOCK = threading.Lock()


def grade(task: Task, code: str) -> TestResult:
    """Grade code against the task's hidden tests. Identical code for the same tests is graded once
    per process (tests are deterministic), which makes repeated runs much faster."""
    key = (backend(), str(task.tests_dir), hashlib.sha256(code.encode()).hexdigest())
    with _GRADES_LOCK:
        if key in _GRADES:
            return _GRADES[key]
    result = run_tests(code, task.tests_dir)
    if not result.error or result.error.startswith("no tests collected"):
        with _GRADES_LOCK:
            _GRADES[key] = result
    return result


def _docstrings(tree):
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                ids.add(id(first.value))
    return ids


def _sites(tree):
    skip = _docstrings(tree)
    sites = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            sites += [(node, "cmp", i) for i, op in enumerate(node.ops) if type(op) in SWAP_CMP]
        elif isinstance(node, ast.BinOp) and type(node.op) in SWAP_BIN:
            sites.append((node, "bin", 0))
        elif isinstance(node, ast.BoolOp):
            sites.append((node, "bool", 0))
        elif isinstance(node, ast.Constant) and id(node) not in skip and isinstance(node.value, (bool, int, str)):
            sites.append((node, "const", 0))
        elif isinstance(node, ast.Return) and node.value is not None:
            sites.append((node, "return", 0))
        if isinstance(node, (ast.FunctionDef, ast.For, ast.While, ast.If, ast.With, ast.Try)):
            sites += [(node, "delete", i) for i, stmt in enumerate(node.body)
                      if not (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant))]
    return sites


def _apply(site):
    node, kind, i = site
    if kind == "cmp":
        old = type(node.ops[i])
        node.ops[i] = SWAP_CMP[old]()
        return f"{old.__name__} -> {type(node.ops[i]).__name__}"
    if kind == "bin":
        old = type(node.op)
        node.op = SWAP_BIN[old]()
        return f"{old.__name__} -> {type(node.op).__name__}"
    if kind == "bool":
        node.op = ast.Or() if isinstance(node.op, ast.And) else ast.And()
        return "and <-> or"
    if kind == "const":
        v = node.value
        node.value = (not v) if isinstance(v, bool) else (v + 1 if isinstance(v, int) else ("" if v else "x"))
        return f"constant {v!r} -> {node.value!r}"
    if kind == "return":
        node.value = ast.Constant(None)
        return "return value -> None"
    stmt = node.body[i]
    node.body[i] = ast.Pass()
    return f"deleted line {getattr(stmt, 'lineno', '?')}"


def mutants(source: str, limit: int | None = None) -> list[tuple[str, str]]:
    """Small planted bugs, spread evenly over the code. Multi-file code is mutated one file at a time."""
    files = bundle.split(source) if bundle.is_bundle(source) else {None: source}
    limit = limit or (MAX_MUTANTS_MULTI if len(files) > 1 else MAX_MUTANTS)
    trees = {p: ast.parse(src) for p, src in files.items()}
    sites = [(p, k) for p, t in trees.items() for k in range(len(_sites(t)))]
    n = len(sites)
    picks = range(n) if n <= limit else sorted({round(k * (n - 1) / (limit - 1)) for k in range(limit)})
    out, seen = [], set()
    for i in picks:
        path, k = sites[i]
        t = copy.deepcopy(trees[path])
        what = _apply(_sites(t)[k])
        new = ast.unparse(ast.fix_missing_locations(t))
        if new == ast.unparse(trees[path]):
            continue
        code = new if path is None else bundle.join({**files, path: new})
        if code not in seen:
            seen.add(code)
            out.append((what if path is None else f"{path}: {what}", code))
    return out


def _folder_hash(folder: Path) -> str:
    h = hashlib.sha256(Path(__file__).read_bytes())
    for f in sorted(folder.rglob("*")):
        if f.is_file() and "__pycache__" not in f.parts:
            h.update(str(f.relative_to(folder)).encode() + f.read_bytes())
    return h.hexdigest()


def _audit_version(task: Task, mutation: bool) -> dict:
    ref, start = grade(task, task.reference), grade(task, task.starter)
    row = {"pair_id": task.pair_id, "wording": task.wording, "tests": ref.total,
           "phrasings": len(task.descriptions), "files": len(bundle.split(task.reference)) if task.multi_file else 1,
           "reference_passed": ref.passed, "starter_passed": start.passed,
           "ok": ref.passed == ref.total > 0 and start.passed < start.total}
    if mutation:
        ms = mutants(task.reference)
        with ThreadPoolExecutor(8) as pool:
            results = list(pool.map(lambda m: grade(task, m[1]), ms))
        missed = [what for (what, _), r in zip(ms, results) if r.passed == r.total]
        row.update(planted_bugs=len(ms), bugs_caught=len(ms) - len(missed),
                   catch_rate=round((len(ms) - len(missed)) / len(ms), 3) if ms else None, missed_bugs=missed)
    return row


def audit_tasks(tasks_dir=None, mutation: bool = True) -> dict:
    tasks_dir = Path(tasks_dir or DEFAULT_TASKS_DIR)
    pairs = load_pairs(tasks_dir)
    from .paths import IN_CHECKOUT, cache_dir
    cache_file = tasks_dir / ".audit_cache.json"
    if not IN_CHECKOUT or not os.access(tasks_dir, os.W_OK):  # installed tasks are read-only
        cache_file = cache_dir() / f"audit-{hashlib.sha256(str(tasks_dir.resolve()).encode()).hexdigest()[:12]}.json"
    try:
        cache = json.loads(cache_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        cache = {}
    rows, problems, changed = [], [], False
    for pair_id, versions in pairs.items():
        for task in versions.values():
            key = f"{pair_id}/{task.wording}/{'m' if mutation else 'n'}/{_folder_hash(task.folder)}"
            if key not in cache:
                cache[key], changed = _audit_version(task, mutation), True
            rows.append(cache[key])
        for field in ("tests", "phrasings"):
            values = {r["wording"]: r[field] for r in rows if r["pair_id"] == pair_id}
            if len(set(values.values())) != 1:
                problems.append(f"{pair_id}: {field} differ between wordings {values}")
    if changed:
        live = {k: v for k, v in cache.items() if any(k.endswith(_folder_hash(t.folder))
                                                       for vs in pairs.values() for t in vs.values())}
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(live, indent=1), encoding="utf-8")
        except OSError:
            pass
    rates = [r["catch_rate"] for r in rows if r.get("catch_rate") is not None]
    return {"ok": all(r["ok"] for r in rows) and not problems, "tasks": rows, "problems": problems,
            "min_catch_rate": min(rates) if rates else None, "catch_rate_target": MIN_CATCH_RATE}


def check_tasks(tasks_dir=None, mutation: bool = True) -> bool:
    audit = audit_tasks(tasks_dir, mutation)
    for r in audit["tasks"]:
        line = (f"{'OK  ' if r['ok'] else 'FAIL'} {r['pair_id']}/{r['wording']}: reference "
                f"{r['reference_passed']}/{r['tests']}, starter {r['starter_passed']}/{r['tests']}, "
                f"{r['phrasings']} phrasing(s)")
        if r.get("catch_rate") is not None:
            flag = "" if r["catch_rate"] >= MIN_CATCH_RATE else "  <- tests miss planted bugs"
            line += f", planted bugs caught {r['bugs_caught']}/{r['planted_bugs']}{flag}"
        print(line)
    for p in audit["problems"]:
        print(f"FAIL {p}")
    weak = [r for r in audit["tasks"] if r.get("catch_rate") is not None and r["catch_rate"] < MIN_CATCH_RATE]
    for r in weak:
        print(f"WARN {r['pair_id']}/{r['wording']} missed: " + "; ".join(r["missed_bugs"][:6]))
    print("All tasks are fair." if audit["ok"] else "Some tasks need fixing.")
    if weak:
        print(f"{len(weak)} task version(s) catch fewer than {MIN_CATCH_RATE:.0%} of planted bugs: add hidden tests.")
    return audit["ok"]
