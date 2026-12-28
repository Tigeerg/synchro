"""One entry point for Synchro regression checks.

Modes:
  fast   - quick backend gate: baseline user scenarios + critical regression
           files + ruff + docs links/manifest (no external LLM calls);
  agent  - live LLM benchmark (scripts/eval/run_bench.py) + summarize.py gates
           (needs a running backend and a token/DB; costs real tokens);
  full   - fast + agent.

Examples:
  python scripts/qa/run_all.py --mode fast
  python scripts/qa/run_all.py --mode fast --frontend
  python scripts/qa/run_all.py --mode agent --base-url http://127.0.0.1:8000/api/v1 \
      --token "$SYNCHRO_BENCH_TOKEN" --repeats 3
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
EVAL = ROOT / "scripts" / "eval"

# Critical regression files mapped to the BUG/BR history (docs/10-changelog/bugs.md).
REGRESSION_FILES = [
    "tests/test_attachments.py",
    "tests/test_file_search.py",
    "tests/test_doc_generate.py",
    "tests/test_doc_edit.py",
    "tests/test_spreadsheet.py",
    "tests/test_file_versions.py",
    "tests/test_chat.py",
    "tests/test_tool_loop.py",
    "tests/test_pending_tools.py",
    "tests/test_confirmations_ux.py",
    "tests/test_workspace_bugs.py",
    "tests/test_chat_folders.py",
    "tests/test_client_patterns.py",
    "tests/test_stream_guard.py",
    "tests/test_answer_constraints.py",
    "tests/test_web_search.py",
    "tests/test_fetch_url.py",
    "tests/test_chat_skills.py",
    "tests/test_answer_quality.py",
    "tests/test_eval_checks.py",
    "tests/test_research.py",
    "tests/test_role_chain.py",
    "tests/test_agent_permissions.py",
    "tests/test_export_import.py",
    "tests/test_branches.py",
    "tests/test_project_folders.py",
    "tests/test_viewer_load.py",
]


def _backend_python() -> str:
    for candidate in (
        BACKEND / ".venv" / "Scripts" / "python.exe",
        BACKEND / ".venv" / "bin" / "python",
    ):
        if candidate.exists():
            return str(candidate)
    return sys.executable


def _run(label: str, command: list[str], cwd: Path = ROOT) -> bool:
    print(f"\n=== {label} ===\n$ {' '.join(command)}", flush=True)
    completed = subprocess.run(
        command, check=False, cwd=cwd, env={**os.environ, "PYTHONIOENCODING": "utf-8"}
    )
    if completed.returncode != 0:
        print(f"FAILED: {label} (exit {completed.returncode})", flush=True)
        return False
    return True


def run_fast(args: argparse.Namespace) -> bool:
    py = _backend_python()
    ok = True
    ok &= _run(
        "baseline scenarios", [py, "-m", "pytest", "tests/baseline", "-q"], BACKEND
    )
    existing = [name for name in REGRESSION_FILES if (BACKEND / name).is_file()]
    ok &= _run(
        f"critical regression ({len(existing)} files)",
        [py, "-m", "pytest", *existing, "-q", "-m", "not postgres"],
        BACKEND,
    )
    ok &= _run("ruff", [py, "-m", "ruff", "check", "."], BACKEND)
    ok &= _run("docs links", [py, str(ROOT / "scripts" / "docs" / "check_links.py")])
    ok &= _run(
        "docs manifest", [py, str(ROOT / "scripts" / "docs" / "check_manifest.py")]
    )
    if args.frontend:
        npm = "npm.cmd" if os.name == "nt" else "npm"
        ok &= _run("frontend typecheck", [npm, "run", "typecheck"], ROOT / "frontend")
        ok &= _run("frontend tests", [npm, "run", "test"], ROOT / "frontend")
    return ok


def run_agent(args: argparse.Namespace) -> bool:
    py = _backend_python()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    bench = [
        py,
        str(EVAL / "run_bench.py"),
        "--out-dir",
        str(out_dir),
        "--repeats",
        str(args.repeats),
    ]
    if args.base_url:
        bench += ["--base-url", args.base_url]
    if args.task:
        for task in args.task:
            bench += ["--task", task]
    if args.run_inside:
        bench = [
            "python",
            "/tmp/run_bench.py",
            "--out-dir",
            "/tmp/eval_out",
            "--repeats",
            str(args.repeats),
        ]
        print(
            "run_inside mode: copy scripts/eval to the backend container and run there"
        )
    ok = _run("agent benchmark", bench)
    results = sorted(out_dir.glob("result_r*.json"))
    if not results:
        print("no benchmark results found", flush=True)
        return False
    summary = [
        py,
        str(EVAL / "summarize.py"),
        "--results",
        *[str(path) for path in results],
        "--out-json",
        str(out_dir / "summary.json"),
    ]
    if args.baseline:
        summary += ["--baseline", str(args.baseline)]
    ok &= _run("agent summary / gates", summary)
    return ok


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["fast", "agent", "full"], default="fast")
    parser.add_argument(
        "--frontend", action="store_true", help="also run frontend typecheck/tests"
    )
    parser.add_argument(
        "--base-url", default=os.environ.get("SYNCHRO_BENCH_BASE_URL", "")
    )
    parser.add_argument("--token", default=os.environ.get("SYNCHRO_BENCH_TOKEN", ""))
    parser.add_argument(
        "--out-dir", default=str(ROOT / "_scratch" / "bench" / "eval_out")
    )
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--task", action="append", default=[])
    parser.add_argument("--baseline", type=Path, default=EVAL / "baseline.json")
    parser.add_argument("--run-inside", action="store_true")
    args = parser.parse_args()
    if args.token:
        os.environ["SYNCHRO_BENCH_TOKEN"] = args.token
    ok = True
    if args.mode in {"fast", "full"}:
        ok &= run_fast(args)
    if args.mode in {"agent", "full"}:
        ok &= run_agent(args)
    print("\nRESULT:", "OK" if ok else "FAILED", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
