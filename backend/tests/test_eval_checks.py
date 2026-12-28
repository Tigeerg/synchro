"""Unit tests for the private-task eval rubric runner (scripts/eval/evaluate.py).

The rubric must accept equivalent valid answers and reject missing facts,
malformed outputs, forbidden content and broken tool trajectories. These tests
are deliberately independent of any Synchro task/output.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve()
EVAL_PATH = HERE.parents[2] / "scripts" / "eval" / "evaluate.py"


def _load_evaluate():  # noqa: ANN202
    spec = importlib.util.spec_from_file_location("synchro_eval_evaluate", EVAL_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


evaluate = _load_evaluate()


def _custom(checks: dict[str, Any], answer: str) -> tuple[bool, list[str]]:
    return evaluate._check_custom({"checks": checks, "answer": answer})


def test_custom_checks_accept_valid_answer_with_synonyms() -> None:
    ok, details = _custom(
        {
            "contains_all": ["UDP", "TCP"],
            "not_contains": ["невозможно"],
            "coverage": [
                {"label": "потери", "patterns": ["потер[яи]", "утеря"]},
                {"label": "подтверждение", "patterns": ["ACK", "подтвержд"]},
                {"label": "очередь", "patterns": ["очеред", "TXQ"]},
            ],
            "min_coverage": 2,
        },
        "UDP не гарантирует доставку; TCP использует подтверждения (ACK), но очередь TXQ общая.",
    )
    assert ok, details


def test_custom_checks_reject_missing_coverage_and_wrong_fact() -> None:
    ok, details = _custom(
        {
            "contains_all": ["400 000"],
            "coverage": [
                {"label": "лимит", "patterns": [r"400\s?000"]},
                {"label": "возврат", "patterns": [r"52\s?000"]},
            ],
            "min_coverage": 2,
        },
        "Лимит взноса 400 000 ₽.",
    )
    assert not ok
    assert any("coverage 1/2" in item for item in details)
    assert any("возврат" in item for item in details)


def test_custom_checks_reject_empty_off_topic_answer() -> None:
    ok, details = _custom(
        {
            "coverage": [
                {"label": "A", "patterns": ["альфа", "alpha"]},
                {"label": "B", "patterns": ["бета", "beta"]},
            ],
            "min_coverage": 1,
        },
        "Не знаю, уточните вопрос.",
    )
    assert not ok
    assert any("coverage 0/2" in item for item in details)


def test_custom_checks_regex_any_and_list_items() -> None:
    checks = {
        "regex_all": [r"Linux"],
        "regex_any": [r"DRO|УЦИ", r"координат"],
        "min_list_items": 3,
    }
    ok, details = _custom(
        checks,
        "LinuxCNC\n1. Координаты осей\n2. Шпиндель\n3. СОЖ",
    )
    assert ok, details
    bad_ok, bad_details = _custom(checks, "LinuxCNC\n- один пункт")
    assert not bad_ok
    assert any("min_list_items" in item for item in bad_details)
    assert any("regex_any" in item for item in bad_details)


def test_custom_checks_json_lines_validate_every_config_line() -> None:
    checks = {"json_lines_valid": True, "contains_all": ['"can_raw"']}
    good = '{"device_id":"ecd001"}\n{"can_raw":{"enable":1,"can_port":1,"ids":["18FEEA21"]}}'
    ok, details = _custom(checks, good)
    assert ok, details
    bad = '{"device_id":"ecd001"}\n{"can_raw": забито}'
    bad_ok, bad_details = _custom(checks, bad)
    assert not bad_ok
    assert any("json_lines_valid" in item for item in bad_details)
    none_ok, none_details = _custom(checks, "просто текст без конфига")
    assert not none_ok
    assert any("no JSON lines" in item for item in none_details)


def test_custom_checks_json_object_and_required_keys() -> None:
    checks = {"json_valid": True, "json_required_keys": ["city", "population"]}
    ok, details = _custom(checks, '{"city":"Казань","population":1257000}')
    assert ok, details
    bad_ok, _ = _custom(checks, '{"city":"Казань"}')
    assert not bad_ok


def test_custom_trajectory_checks_enforce_tools_and_failures() -> None:
    task_ok = {
        "tool_names": ["web_search", "fetch_url"],
        "tool_failures": [],
        "trajectory": {
            "require_all_tools": ["web_search"],
            "forbid_tools": ["run_python"],
            "max_tool_calls": 4,
            "no_tool_failures": True,
        },
    }
    ok, notes = evaluate._check_trajectory("private", task_ok, "synchro")
    assert ok, notes

    task_fail = {
        "tool_names": ["web_search", "run_python"],
        "tool_failures": [{"skill": "web_search", "summary": "error"}],
        "trajectory": {
            "require_all_tools": ["fetch_url"],
            "forbid_tools": ["run_python"],
            "max_tool_calls": 1,
            "no_tool_failures": True,
        },
    }
    bad_ok, bad_notes = evaluate._check_trajectory("private", task_fail, "synchro")
    assert not bad_ok
    text = " | ".join(bad_notes)
    assert "required tool missing: fetch_url" in text
    assert "forbidden tool used: run_python" in text
    assert "too many tool calls" in text
    assert "tool failures present" in text


def test_opencode_normalization_keeps_rubric_and_checks() -> None:
    tasks = [
        {
            "task_id": "t",
            "answer": "ok",
            "tool_calls": [{"tool": "web_search"}],
            "checks": {"contains_all": ["ok"]},
            "trajectory": {"no_tool_failures": True},
        }
    ]
    normalized = evaluate._normalize_side(tasks, "opencode")
    assert normalized[0]["checks"] == {"contains_all": ["ok"]}
    assert normalized[0]["trajectory"] == {"no_tool_failures": True}
