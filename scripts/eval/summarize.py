"""Summarize Synchro eval runs: pass@k, p50/p95 latency/cost and gates.

Reads one or more ``result_r*.json`` files produced by ``scripts/eval/run_bench.py``,
evaluates each with ``evaluate.py``'s deterministic checks and prints a compact
report. When ``--baseline`` exists, compares aggregate metrics to its ``gates``
and exits non-zero on regression.

Usage:
  python scripts/eval/summarize.py --results _scratch/bench/eval/result_r1.json \
      _scratch/bench/eval/result_r2.json _scratch/bench/eval/result_r3.json \
      --baseline scripts/eval/baseline.json
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import evaluate as eval_mod


def _percentile(values: list[float], percent: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = (len(ordered) - 1) * percent
    lower = int(index)
    upper = min(lower + 1, len(ordered) - 1)
    weight = index - lower
    return round(ordered[lower] + (ordered[upper] - ordered[lower]) * weight, 2)


def summarize(
    result_paths: list[Path],
    *,
    baseline_path: Path | None = None,
) -> tuple[dict[str, Any], list[str]]:
    runs: list[dict[str, Any]] = []
    task_outcomes: dict[str, list[bool]] = {}
    task_trajectories: dict[str, list[bool]] = {}
    task_times: dict[str, list[float]] = {}
    task_costs: dict[str, list[float]] = {}
    for path in result_paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        tasks = data.get("tasks") or []
        # Results may have been copied off the server/container: resolve
        # saved_files by basename in the sibling files_r* directory. Prefer the
        # directory for this repeat (result_r2.json -> files_r2) so runs that
        # produce the same filename are not compared against the first run.
        files_dirs = sorted(path.parent.glob("files_r*"))
        repeat_match = re.search(r"result_r(\d+)\.json$", path.name)
        preferred_dir = path.parent / f"files_r{repeat_match.group(1)}" if repeat_match else None
        search_dirs = list(files_dirs)
        if preferred_dir is not None and preferred_dir.is_dir():
            search_dirs = [preferred_dir, *[d for d in files_dirs if d != preferred_dir]]
        for task in tasks:
            resolved_files = []
            for saved in task.get("saved_files") or []:
                candidate = Path(saved)
                if not candidate.is_file():
                    name = candidate.name
                    for directory in search_dirs:
                        local_candidate = directory / name
                        if local_candidate.is_file():
                            candidate = local_candidate
                            break
                resolved_files.append(str(candidate))
            task["saved_files"] = resolved_files
        evaluated = eval_mod.evaluate_side("synchro", tasks, None)
        runs.append(
            {
                "file": str(path),
                "outcome_passed": evaluated["outcome_passed"],
                "outcome_total": evaluated["outcome_total"],
                "trajectory_passed": evaluated["trajectory_passed"],
                "elapsed_total_seconds": round(
                    sum(float(row.get("elapsed_seconds") or 0) for row in evaluated["rows"]),
                    2,
                ),
                "cost_total_rub": round(
                    sum(float(row.get("cost") or 0) for row in evaluated["rows"]), 2
                ),
            }
        )
        for row in evaluated["rows"]:
            task_id = row["task_id"]
            task_outcomes.setdefault(task_id, []).append(bool(row["outcome_ok"]))
            task_trajectories.setdefault(task_id, []).append(bool(row["trajectory_ok"]))
            if row.get("elapsed_seconds") is not None:
                task_times.setdefault(task_id, []).append(float(row["elapsed_seconds"]))
            if row.get("cost") is not None:
                task_costs.setdefault(task_id, []).append(float(row["cost"]))

    all_outcome_attempts = [value for values in task_outcomes.values() for value in values]
    all_trajectory_attempts = [value for values in task_trajectories.values() for value in values]
    all_task_times = [float(v) for values in task_times.values() for v in values]
    all_task_costs = [float(v) for values in task_costs.values() for v in values]
    per_task = {}
    for task_id, outcomes in task_outcomes.items():
        trajectories = task_trajectories[task_id]
        per_task[task_id] = {
            "outcome_pass_at_1": round(sum(outcomes) / len(outcomes), 3),
            "outcome_pass_at_k": 1.0 if any(outcomes) else 0.0,
            "outcome_runs": [1 if item else 0 for item in outcomes],
            "trajectory_runs": [1 if item else 0 for item in trajectories],
            "p50_seconds": _percentile(task_times.get(task_id, []), 0.5),
            "p95_seconds": _percentile(task_times.get(task_id, []), 0.95),
            "median_cost_rub": round(statistics.median(task_costs[task_id]), 2)
            if task_costs.get(task_id)
            else None,
        }
    summary: dict[str, Any] = {
        "runs": len(runs),
        "run_results": runs,
        "outcome_rate": round(sum(all_outcome_attempts) / len(all_outcome_attempts), 3)
        if all_outcome_attempts
        else 0.0,
        "trajectory_rate": round(sum(all_trajectory_attempts) / len(all_trajectory_attempts), 3)
        if all_trajectory_attempts
        else 0.0,
        "p50_task_seconds": _percentile(all_task_times, 0.5),
        "p95_task_seconds": _percentile(all_task_times, 0.95),
        "median_task_cost_rub": round(statistics.median(all_task_costs), 2)
        if all_task_costs
        else None,
        "median_run_seconds": round(
            statistics.median(run["elapsed_total_seconds"] for run in runs), 2
        )
        if runs
        else None,
        "median_run_cost_rub": round(statistics.median(run["cost_total_rub"] for run in runs), 2)
        if runs
        else None,
        "tasks": per_task,
    }
    gate_failures: list[str] = []
    if baseline_path is not None and baseline_path.is_file():
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
        gates = baseline.get("gates") or {}
        checks = [
            ("outcome_rate", "min_outcome_rate", ">="),
            ("trajectory_rate", "min_trajectory_rate", ">="),
            ("p95_task_seconds", "max_p95_seconds", "<="),
            ("median_run_cost_rub", "max_median_run_cost_rub", "<="),
            ("median_run_seconds", "max_median_run_seconds", "<="),
        ]
        for metric, key, direction in checks:
            limit = gates.get(key)
            value = summary.get(metric)
            if limit is None or value is None:
                continue
            if direction == ">=" and value < limit:
                gate_failures.append(f"{metric}={value} < {limit}")
            if direction == "<=" and value > limit:
                gate_failures.append(f"{metric}={value} > {limit}")
        task_pass_gate = gates.get("min_task_pass_at_k")
        if task_pass_gate is not None:
            for task_id in baseline.get("task_ids") or []:
                task = summary["tasks"].get(task_id)
                if task is None:
                    gate_failures.append(f"missing task {task_id}")
                elif float(task["outcome_pass_at_k"]) < float(task_pass_gate):
                    gate_failures.append(
                        f"task {task_id} pass@k={task['outcome_pass_at_k']} < {task_pass_gate}"
                    )
    return summary, gate_failures


def print_report(summary: dict[str, Any]) -> None:
    print(f"Runs: {summary['runs']}")
    print(
        f"Outcome pass rate: {summary['outcome_rate']:.3f} | "
        f"trajectory: {summary['trajectory_rate']:.3f} | "
        f"p50/p95 task: {summary['p50_task_seconds']}s/{summary['p95_task_seconds']}s | "
        f"median run: {summary['median_run_seconds']}s, "
        f"{summary['median_run_cost_rub']} ₽"
    )
    for task_id, item in summary["tasks"].items():
        print(
            f"  {task_id:22} pass@1={item['outcome_pass_at_1']:.2f} "
            f"pass@k={item['outcome_pass_at_k']:.2f} "
            f"runs={item['outcome_runs']} p95={item['p95_seconds']}s "
            f"cost={item['median_cost_rub']}₽"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", nargs="+", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, default=HERE / "baseline.json")
    parser.add_argument("--out-json", type=Path, default=None)
    parser.add_argument("--no-gates", action="store_true")
    args = parser.parse_args()
    summary, failures = summarize(
        args.results, baseline_path=None if args.no_gates else args.baseline
    )
    print_report(summary)
    if args.out_json:
        args.out_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_json.write_text(
            json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"wrote {args.out_json}")
    if failures:
        print("GATES FAILED: " + "; ".join(failures))
        return 1
    print("GATES OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
