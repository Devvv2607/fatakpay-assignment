"""Harness bench: same model, same repo, same task, different coding agents.

Commands
  python bench.py new <tool> <run>            fresh copy of repo/ in ../harness-bench-runs/<tool>-<run>
  python bench.py import <tool> <run> <dir>   score work an agent already did in another folder <dir>
  python bench.py score <tool> <run> [opts]   score that run, write <run folder>/score.json
  python bench.py report                      aggregate all scored runs into results.md and results.csv

Score options (things only you can observe, read them off the tool's UI):
  --model "Claude Sonnet 5.5"  --minutes 7.5  --interventions 0  --cost "41 credits"  --notes "..."
"""

import argparse
import ast
import csv
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO = ROOT / "repo"
HIDDEN = ROOT / "hidden_tests" / "test_hidden.py"
# Runs live OUTSIDE the kit, so an agent opened on a run folder cannot see hidden_tests/ or _reference/.
RUNS = ROOT.parent / "harness-bench-runs"
ORIGINAL_TESTS = 3
ORIGINAL_TEST_NAMES = ["test_buyin_and_cashout_balance", "test_float_money_is_rejected",
                       "test_buyin_must_be_positive"]
SKIP = shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache", ".ruff_cache", "score.json")
REPO_SHA = "b4b5deb72a9c0ae1a4547e0127061aabbc923aec663c1c22ba8bbedb120492a9"
PUBLIC_API = ["Ledger", "SettlementError", "Transfer", "settle", "to_money"]


def sh(cmd, cwd, check=False):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=check)


def run_dir(tool, run):
    return RUNS / f"{tool}-{run}"


def repo_sha(path):
    h = hashlib.sha256()
    for f in sorted(p for p in path.rglob("*") if p.is_file() and "__pycache__" not in p.parts
                    and ".pytest_cache" not in p.parts and ".ruff_cache" not in p.parts):
        h.update(f.relative_to(path).as_posix().encode())
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()


def check_pristine():
    if repo_sha(REPO) != REPO_SHA:
        sys.exit("repo/ has been modified, probably by an agent working in it directly. "
                 "Restore repo/ from harness-bench.zip before creating runs.")


def make_baseline(dest):
    check_pristine()
    if dest.exists():
        sys.exit(f"{dest} already exists")
    shutil.copytree(REPO, dest, ignore=SKIP)
    sh(["git", "init", "-q"], dest, check=True)
    sh(["git", "add", "-A"], dest, check=True)
    sh(["git", "-c", "user.name=bench", "-c", "user.email=bench@local",
        "commit", "-qm", "baseline"], dest, check=True)


def cmd_new(args):
    dest = run_dir(args.tool, args.run)
    make_baseline(dest)
    print(f"Created {dest}\nOpen ONLY this folder in {args.tool}, paste the prompt from TASK.md, "
          f"then run: python bench.py score {args.tool} {args.run} --model ... --minutes ...")


def cmd_import(args):
    src = Path(args.dir).resolve()
    if not (src / "splitpot").is_dir():
        sys.exit(f"{src} does not look like the splitpot repo (no splitpot/ folder)")
    dest = run_dir(args.tool, args.run)
    make_baseline(dest)
    shutil.copytree(src, dest, ignore=SKIP, dirs_exist_ok=True)
    print(f"Imported {src} into {dest} on top of a clean baseline. Now run: "
          f"python bench.py score {args.tool} {args.run} --model ...")


def junit_counts(xml_path):
    if not xml_path.exists():
        return {"total": 0, "passed": 0, "failed": 0, "errors": 0, "skipped": 0,
                "groups_total": 0, "groups_passed": 0, "groups_failed": []}
    root = ET.parse(xml_path).getroot()
    suites = [root] if root.tag == "testsuite" else list(root)
    t = sum(int(s.get("tests", 0)) for s in suites)
    f = sum(int(s.get("failures", 0)) for s in suites)
    e = sum(int(s.get("errors", 0)) for s in suites)
    k = sum(int(s.get("skipped", 0)) for s in suites)
    groups: dict[str, bool] = {}
    for case in root.iter("testcase"):
        group = case.get("name", "").split("[")[0]
        ok = not any(child.tag in ("failure", "error", "skipped") for child in case)
        groups[group] = groups.get(group, True) and ok
    return {"total": t, "passed": t - f - e - k, "failed": f, "errors": e, "skipped": k,
            "groups_total": len(groups), "groups_passed": sum(groups.values()),
            "groups_failed": sorted(g for g, ok in groups.items() if not ok)}


def pytest_counts(cwd, target, name):
    with tempfile.TemporaryDirectory() as out:
        xml = Path(out) / f"{name}.xml"
        proc = sh([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                   f"--junitxml={xml}", target], cwd)
        counts = junit_counts(xml)
    counts["exit_code"] = proc.returncode
    counts["tail"] = (proc.stdout + proc.stderr).strip().splitlines()[-3:]
    return counts


def float_violations(pkg):
    hits = []
    for path in sorted(pkg.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, float):
                hits.append(f"{path.name}:{node.lineno} float literal")
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "float":
                hits.append(f"{path.name}:{node.lineno} float() call")
    return hits


def diff_stats(repo):
    sh(["git", "add", "-A", "-N"], repo)  # intent-to-add so new files appear in the diff
    out = sh(["git", "diff", "--numstat", "HEAD"], repo).stdout
    files, added, deleted, code_added = [], 0, 0, 0
    for line in out.splitlines():
        a, d, name = line.split("\t", 2)
        a = int(a) if a.isdigit() else 0
        d = int(d) if d.isdigit() else 0
        files.append(name)
        added += a
        deleted += d
        if name.endswith(".py"):
            code_added += a
    tests_touched = original_tests_changed(repo)
    return {"files_changed": len(files), "files": files, "lines_added": added,
            "lines_deleted": deleted, "py_lines_added": code_added,
            "original_tests_modified": tests_touched}


def test_sources(text):
    tree = ast.parse(text)
    return {n.name: ast.get_source_segment(text, n) for n in tree.body
            if isinstance(n, ast.FunctionDef) and n.name in ORIGINAL_TEST_NAMES}


def original_tests_changed(repo):
    """True if any of the 3 original test functions was edited or removed. Appending new tests is fine."""
    before = test_sources(sh(["git", "show", "HEAD:tests/test_ledger.py"], repo).stdout)
    path = repo / "tests" / "test_ledger.py"
    after = test_sources(path.read_text(encoding="utf-8")) if path.exists() else {}
    return any(after.get(name) != src for name, src in before.items())


def api_preserved(repo):
    code = f"import splitpot; missing=[n for n in {PUBLIC_API!r} if not hasattr(splitpot, n)]; print(missing)"
    proc = sh([sys.executable, "-c", code], repo)
    return proc.returncode == 0 and proc.stdout.strip() == "[]"


def ruff_issues(repo):
    if not shutil.which("ruff"):
        return None
    proc = sh(["ruff", "check", "--output-format", "json", "splitpot", "tests"], repo)
    try:
        return len(json.loads(proc.stdout or "[]"))
    except json.JSONDecodeError:
        return None


def cmd_score(args):
    repo = run_dir(args.tool, args.run)
    if not repo.exists():
        sys.exit(f"{repo} not found; run `python bench.py new {args.tool} {args.run}` first")
    own = pytest_counts(repo, "tests", "own")
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "repo"
        shutil.copytree(repo, copy, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        (copy / "hidden").mkdir()
        shutil.copy(HIDDEN, copy / "hidden" / "test_hidden.py")
        hidden = pytest_counts(copy, "hidden", "hidden")
    score = {
        "tool": args.tool, "run": args.run, "model": args.model, "minutes": args.minutes,
        "interventions": args.interventions, "cost": args.cost, "notes": args.notes,
        "hidden_checks_passed": hidden["groups_passed"], "hidden_checks_total": hidden["groups_total"],
        "hidden_checks_failed": hidden["groups_failed"],
        "hidden_passed": hidden["passed"], "hidden_total": hidden["total"],
        "hidden_pass_rate": round(hidden["passed"] / hidden["total"], 3) if hidden["total"] else 0.0,
        "own_tests_total": own["total"], "own_tests_passed": own["passed"],
        "agent_tests_added": max(own["total"] - ORIGINAL_TESTS, 0),
        "float_violations": float_violations(repo / "splitpot"),
        "ruff_issues": ruff_issues(repo),
        "api_preserved": api_preserved(repo),
        **diff_stats(repo),
        "hidden_tail": hidden["tail"], "own_tail": own["tail"],
    }
    (repo / "score.json").write_text(json.dumps(score, indent=2))
    keys = ["hidden_checks_passed", "hidden_checks_total", "hidden_checks_failed",
            "hidden_passed", "hidden_total", "own_tests_passed", "own_tests_total",
            "agent_tests_added", "float_violations", "ruff_issues", "api_preserved",
            "files_changed", "py_lines_added", "original_tests_modified"]
    for k in keys:
        print(f"{k:>24}: {score[k]}")


def cmd_report(_args):
    rows = []
    for path in sorted(RUNS.glob("*/score.json")):
        s = json.loads(path.read_text())
        rows.append({
            "tool": s["tool"], "run": s["run"], "model": s["model"],
            "hidden checks": f'{s["hidden_checks_passed"]}/{s["hidden_checks_total"]}',
            "hidden cases": f'{s["hidden_passed"]}/{s["hidden_total"]}',
            "own tests pass": f'{s["own_tests_passed"]}/{s["own_tests_total"]}',
            "tests added": s["agent_tests_added"],
            "float uses": len(s["float_violations"]),
            "ruff": s["ruff_issues"], "API kept": s["api_preserved"],
            "files changed": s["files_changed"], "py lines added": s["py_lines_added"],
            "orig tests edited": s["original_tests_modified"],
            "minutes": s["minutes"], "interventions": s["interventions"], "cost": s["cost"],
        })
    if not rows:
        sys.exit("no scored runs yet")
    with open(ROOT / "results.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    head = "| " + " | ".join(rows[0]) + " |"
    sep = "|" + "---|" * len(rows[0])
    body = ["| " + " | ".join(str(v) for v in r.values()) + " |" for r in rows]
    (ROOT / "results.md").write_text("\n".join([head, sep, *body]) + "\n", encoding="utf-8")
    print("\n".join([head, sep, *body]))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    n = sub.add_parser("new")
    n.add_argument("tool")
    n.add_argument("run")
    s = sub.add_parser("score")
    s.add_argument("tool")
    s.add_argument("run")
    s.add_argument("--model", default="")
    s.add_argument("--minutes", type=float, default=None)
    s.add_argument("--interventions", type=int, default=None)
    s.add_argument("--cost", default="")
    s.add_argument("--notes", default="")
    i = sub.add_parser("import")
    i.add_argument("tool")
    i.add_argument("run")
    i.add_argument("dir")
    sub.add_parser("report")
    args = p.parse_args()
    {"new": cmd_new, "import": cmd_import, "score": cmd_score, "report": cmd_report}[args.cmd](args)


if __name__ == "__main__":
    main()
