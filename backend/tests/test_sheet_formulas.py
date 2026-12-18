"""T3: bounded pure-Python spreadsheet formula value preview evaluator."""

from __future__ import annotations

import pytest

from app.services.sheet_formulas import (
    evaluate_formula,
    evaluate_sheet_formulas,
)


def _value(formula: str, cells: dict | None = None):
    result = evaluate_formula(formula, cells)
    assert result.status == "ok", result
    return result.value


def test_arithmetic_parentheses_comparisons_strings_and_booleans() -> None:
    assert _value("=1+2*3") == 7
    assert _value("=(1+2)*3") == 9
    assert _value("=10/4") == 2.5
    assert _value("=2^3") == 8
    assert _value("=-5+2") == -3
    assert _value("=1=1") is True
    assert _value("=1<>2") is True
    assert _value("=2>=2") is True
    assert _value("=2<3") is True
    assert _value('="a"="A"') is True
    assert _value("=TRUE") is True
    assert _value("=FALSE") is False
    assert _value('="hello"') == "hello"


def test_references_ranges_and_empty_cells() -> None:
    cells = {
        "A1": 10,
        "A2": 20,
        "A3": "text",
        "A4": None,
        "A5": 30,
        "B1": 1.5,
    }
    assert _value("=B1+2.5", cells) == 4
    assert _value("=Z9+5", cells) == 5  # empty cell in arithmetic = 0
    assert _value("=SUM(A1:A5)", cells) == 60
    assert _value("=AVERAGE(A1:A5)", cells) == 20
    assert _value("=COUNT(A1:A5)", cells) == 3
    assert _value("=COUNTA(A1:A5)", cells) == 4
    assert _value("=MIN(A1:A5)", cells) == 10
    assert _value("=MAX(A1:A5)", cells) == 30
    assert _value("=SUM(A1:A5; 5, 6)", cells) == 71
    assert _value("=ROUND(AVERAGE(A1:A5), 1)", cells) == 20


def test_if_round_nesting_and_lazy_branches() -> None:
    cells = {"A1": 10, "A2": 20}
    assert _value('=IF(A1>5, "да", "нет")', cells) == "да"
    assert _value('=IF(A1<5, "да", "нет")', cells) == "нет"
    assert _value("=IF(FALSE, 1, 2)", cells) == 2
    assert _value("=IF(TRUE, 5, 1/0)", cells) == 5
    assert _value("=IF(FALSE, VLOOKUP(A1,A1:B2,2,FALSE), 7)", cells) == 7
    assert _value("=IF(TRUE, IF(A1=10, A2*2, 0), 0)", cells) == 40
    assert _value("=ROUND(2.345, 2)") == 2.35
    assert _value("=ROUND(-2.345, 2)") == -2.35
    assert _value("=ROUND(1234, -2)") == 1200


@pytest.mark.parametrize(
    "formula",
    [
        "=1/0",
        "=SUM(",
        "=1+",
        "=VLOOKUP(A1,B1:C2,2,FALSE)",
        "=Лист2!A1",
        "='Sheet 1'!A1",
        "=1+*2",
    ],
)
def test_division_syntax_unsupported_functions_and_cross_sheet(formula: str) -> None:
    result = evaluate_formula(formula, {"A1": 1})
    assert result.value is None
    assert result.status in {"unsupported", "error"}


def test_cycle_links_return_error_without_crashing() -> None:
    results = evaluate_sheet_formulas(
        {
            "A1": "=B1+1",
            "B1": "=A1+1",
            "C1": "=1+1",
        }
    )
    assert results["A1"].value is None and results["A1"].status == "error"
    assert results["B1"].value is None and results["B1"].status == "error"
    assert results["C1"].value == 2 and results["C1"].status == "ok"


def test_memoized_formula_references_and_chain() -> None:
    results = evaluate_sheet_formulas(
        {
            "A1": 2,
            "A2": "=A1*3",
            "A3": "=A2+A1",
        }
    )
    assert results["A2"].value == 6
    assert results["A3"].value == 8


def test_limits_formulas_depth_and_steps() -> None:
    limited = evaluate_sheet_formulas(
        {
            "A1": "=1+1",
            "B1": "=A1+1",
        },
        max_formulas=1,
    )
    assert limited["A1"].status == "ok"
    assert limited["A1"].value == 2
    assert limited["B1"].status == "error"
    assert limited["B1"].value is None

    deep = evaluate_formula("=" + "(" * 100 + "1" + ")" * 100)
    assert deep.value is None and deep.status == "error"

    chain = {f"A{index}": f"=A{index + 1}+1" for index in range(1, 60)}
    chain["A60"] = 1
    chain_results = evaluate_sheet_formulas(chain)
    assert chain_results["A1"].value is None
    assert chain_results["A1"].status == "error"

    steps = evaluate_sheet_formulas({"A1": "=1+2+3+4+5"}, max_steps=2)
    assert steps["A1"].value is None and steps["A1"].status == "error"
