"""Focused unit tests for the pure-computation business skills.

These handlers do no DB/files/network work, so they are called directly with a
minimal (all-``None``) ``SkillContext`` — the validation paths raise before any
context use, and the success paths only compute numbers/markdown.
"""

from __future__ import annotations

import math

import pytest

from app.skills.handlers import (
    SkillContext,
    SkillError,
    competency_matrix,
    doc_diff,
    positioning_statement,
    reconcile_lists,
    unit_economics,
)

_CONTEXT = SkillContext(session=None, user=None, conversation=None)


# --- unit_economics -----------------------------------------------------------


async def test_unit_economics_contribution_margin_and_break_even() -> None:
    result = await unit_economics(
        _CONTEXT,
        {"price": 100, "variable_cost": 30, "fixed_costs": 1400, "units": 100},
    )
    payload = result.payload
    assert payload["fee"] == 0.0
    assert payload["contribution"] == 70.0
    assert payload["margin_percent"] == 70.0
    assert payload["break_even_units"] == 20
    assert payload["revenue"] == 10000.0
    assert payload["profit"] == 5600.0
    assert result.summary == "маржа 70.0%, безубыточность 20 ед."


async def test_unit_economics_fee_deducted_and_no_units() -> None:
    result = await unit_economics(_CONTEXT, {"price": 200, "variable_cost": 50, "fee_percent": 10})
    payload = result.payload
    assert payload["fee"] == 20.0
    assert payload["contribution"] == 130.0
    assert payload["margin_percent"] == 65.0
    assert payload["break_even_units"] == 0  # no fixed costs -> break-even at 0
    assert payload["revenue"] is None
    assert payload["profit"] is None


async def test_unit_economics_negative_margin_reports_no_break_even() -> None:
    result = await unit_economics(
        _CONTEXT, {"price": 100, "variable_cost": 120, "fixed_costs": 500}
    )
    payload = result.payload
    assert payload["contribution"] == -20.0
    assert payload["margin_percent"] == -20.0
    assert payload["break_even_units"] is None
    assert "маржа <= 0" in result.summary


async def test_unit_economics_validates_arguments() -> None:
    with pytest.raises(SkillError):
        await unit_economics(_CONTEXT, {"variable_cost": 10})
    with pytest.raises(SkillError):
        await unit_economics(_CONTEXT, {"price": True, "variable_cost": 10})
    with pytest.raises(SkillError):
        await unit_economics(_CONTEXT, {"price": 100, "variable_cost": -1})
    with pytest.raises(SkillError):
        await unit_economics(_CONTEXT, {"price": 0, "variable_cost": 10})
    with pytest.raises(SkillError):
        await unit_economics(_CONTEXT, {"price": 100, "variable_cost": 10, "fee_percent": 150})


# --- reconcile_lists ----------------------------------------------------------

_LEFT = "Счёт 1: 100\nСчёт 2: 200\nСчёт 3: 300\nБез разделителя"
_RIGHT = "Счёт 1: 100\nСчёт 2: 250\nСчёт 4: 400"


async def test_reconcile_lists_classifies_rows() -> None:
    result = await reconcile_lists(_CONTEXT, {"left": _LEFT, "right": _RIGHT})
    payload = result.payload
    assert payload["counts"] == {
        "matched": 1,
        "mismatch": 1,
        "only_left": 1,
        "only_right": 1,
    }
    assert payload["matched"] == [{"key": "Счёт 1", "left": 100.0, "right": 100.0}]
    assert payload["mismatch"] == [{"key": "Счёт 2", "left": 200.0, "right": 250.0, "diff": -50.0}]
    assert payload["only_left"] == [{"key": "Счёт 3", "value": 300.0}]
    assert payload["only_right"] == [{"key": "Счёт 4", "value": 400.0}]
    assert payload["unparsed_left"] == ["Без разделителя"]
    assert payload["unparsed_right"] == []
    assert result.summary == (
        "«слева» ↔ «справа»: совпало 1, расхождения 1, только слева 1, только справа 1"
    )


async def test_reconcile_lists_honors_tolerance_and_currency() -> None:
    left = "Товар: 1 000 ₽;Услуга: 500 руб."
    right = "Товар=1050,0\nУслуга: 500"
    result = await reconcile_lists(
        _CONTEXT,
        {
            "left": left,
            "right": right,
            "tolerance": 50,
            "label_left": "акт",
            "label_right": "счёт",
        },
    )
    payload = result.payload
    assert payload["counts"]["matched"] == 2
    assert payload["counts"]["mismatch"] == 0
    assert payload["matched"] == [
        {"key": "Товар", "left": 1000.0, "right": 1050.0},
        {"key": "Услуга", "left": 500.0, "right": 500.0},
    ]
    assert payload["label_left"] == "акт"
    assert payload["label_right"] == "счёт"


async def test_reconcile_lists_requires_both_sides() -> None:
    with pytest.raises(SkillError):
        await reconcile_lists(_CONTEXT, {"left": _LEFT})


# --- doc_diff -----------------------------------------------------------------


async def test_doc_diff_counts_lines() -> None:
    result = await doc_diff(
        _CONTEXT,
        {"left": "alpha\nbeta\ngamma", "right": "alpha\nBETA\ngamma\ndelta"},
    )
    payload = result.payload
    assert payload["added"] == 2  # "BETA" and "delta"
    assert payload["removed"] == 1  # "beta"
    assert payload["diff"]
    assert result.summary == "добавлено 2, удалено 1 строк"


async def test_doc_diff_missing_right_and_context_bounds() -> None:
    with pytest.raises(SkillError):
        await doc_diff(_CONTEXT, {"left": "a"})
    with pytest.raises(SkillError):
        await doc_diff(_CONTEXT, {"left": "a", "right": "b", "context": 9})
    with pytest.raises(SkillError):
        await doc_diff(_CONTEXT, {"left": "a", "right": "b", "context": -1})


# --- positioning_statement ----------------------------------------------------


async def test_positioning_statement_is_deterministic() -> None:
    result = await positioning_statement(
        _CONTEXT,
        {
            "target": "владельцы малого бизнеса",
            "need": "теряют время на рутине",
            "product": "Synchro",
            "benefit": "автоматизирует отчёты",
        },
    )
    payload = result.payload
    assert payload["statement"] == (
        "Для владельцы малого бизнеса, которые теряют время на рутине, "
        "Synchro даёт автоматизирует отчёты."
    )
    assert "| Отличие | — |" in payload["markdown"]
    assert "| Подтверждение | — |" in payload["markdown"]
    assert result.summary == "позиционирование собрано: Synchro"


async def test_positioning_statement_with_alternative_and_proof() -> None:
    result = await positioning_statement(
        _CONTEXT,
        {
            "target": "команды",
            "need": "тонут в переписке",
            "product": "Продукт",
            "benefit": "собирает знания в одном месте",
            "alternative": "хаоса в мессенджерах",
            "proof": "12 кейсов",
        },
    )
    assert result.payload["statement"] == (
        "Для команды, которые тонут в переписке, Продукт даёт "
        "собирает знания в одном месте, в отличие от хаоса в мессенджерах."
    )
    assert "| Подтверждение | 12 кейсов |" in result.payload["markdown"]


async def test_positioning_statement_requires_core_fields() -> None:
    with pytest.raises(SkillError):
        await positioning_statement(_CONTEXT, {"target": "x", "need": "y", "product": "z"})


# --- competency_matrix --------------------------------------------------------


async def test_competency_matrix_normalizes_weights_and_ranks() -> None:
    result = await competency_matrix(
        _CONTEXT,
        {
            "role": "Аналитик",
            "criteria": [
                {"name": "Опыт", "weight": 3},
                {"name": "Навыки", "weight": 1},
            ],
            "candidates": [
                {"name": "Аня", "scores": [8, 6]},
                {"name": "Борис", "scores": [5, 10]},
            ],
        },
    )
    payload = result.payload
    assert payload["criteria"] == [
        {"name": "Опыт", "weight": 3.0, "weight_percent": 75.0},
        {"name": "Навыки", "weight": 1.0, "weight_percent": 25.0},
    ]
    assert payload["candidates"] == [
        {"name": "Аня", "score": 7.5, "rank": 1},
        {"name": "Борис", "score": 6.25, "rank": 2},
    ]
    assert "матрица «Аналитик»" in result.summary
    assert "лучший — Аня" in result.summary
    assert "| Кандидат | Опыт | Навыки | Итог |" in payload["markdown"]


async def test_competency_matrix_pads_missing_scores_with_zero() -> None:
    result = await competency_matrix(
        _CONTEXT,
        {
            "role": "Роль",
            "criteria": [{"name": "A", "weight": 1}, {"name": "B", "weight": 1}],
            "candidates": [{"name": "X", "scores": [10]}],
        },
    )
    assert result.payload["candidates"][0]["score"] == 5.0


async def test_competency_matrix_rejects_more_scores_than_criteria() -> None:
    with pytest.raises(SkillError):
        await competency_matrix(
            _CONTEXT,
            {
                "role": "Роль",
                "criteria": [{"name": "A", "weight": 1}],
                "candidates": [{"name": "X", "scores": [1, 2]}],
            },
        )


# --- verification follow-ups (rounding, limits, safety) -----------------------


async def test_reconcile_lists_rounds_money_to_two_decimals() -> None:
    result = await reconcile_lists(
        _CONTEXT,
        {"left": "A: 10.126\nB: 3.14159", "right": "A: 10.1\nC: 2.71828"},
    )
    payload = result.payload
    assert payload["mismatch"] == [{"key": "A", "left": 10.13, "right": 10.1, "diff": 0.03}]
    assert payload["only_left"] == [{"key": "B", "value": 3.14}]
    assert payload["only_right"] == [{"key": "C", "value": 2.72}]


async def test_handlers_enforce_max_length() -> None:
    with pytest.raises(SkillError):
        await reconcile_lists(_CONTEXT, {"left": "A: 1", "right": "A: 1", "label_left": "x" * 41})
    with pytest.raises(SkillError):
        await reconcile_lists(_CONTEXT, {"left": "A: 1", "right": "A: 1", "label_right": "x" * 41})
    with pytest.raises(SkillError):
        await positioning_statement(
            _CONTEXT, {"target": "x" * 301, "need": "n", "product": "p", "benefit": "b"}
        )
    with pytest.raises(SkillError):
        await positioning_statement(
            _CONTEXT, {"target": "t", "need": "x" * 501, "product": "p", "benefit": "b"}
        )
    with pytest.raises(SkillError):
        await competency_matrix(
            _CONTEXT, {"role": "r" * 201, "criteria": [{"name": "c", "weight": 1}]}
        )
    with pytest.raises(SkillError):
        await competency_matrix(
            _CONTEXT, {"role": "r", "criteria": [{"name": "c" * 121, "weight": 1}]}
        )
    with pytest.raises(SkillError):
        await competency_matrix(
            _CONTEXT,
            {
                "role": "r",
                "criteria": [{"name": "c", "weight": 1}],
                "candidates": [{"name": "n" * 121}],
            },
        )


async def test_unit_economics_rejects_numbers_above_maximum() -> None:
    with pytest.raises(SkillError):
        await unit_economics(_CONTEXT, {"price": 2_000_000_000_000, "variable_cost": 0})
    with pytest.raises(SkillError):
        await unit_economics(_CONTEXT, {"price": 100, "variable_cost": 2_000_000_000_000})


async def test_unit_economics_large_values_stay_finite() -> None:
    result = await unit_economics(
        _CONTEXT,
        {"price": 1_000_000_000_000, "variable_cost": 0, "units": 100_000_000},
    )
    payload = result.payload
    assert math.isfinite(payload["revenue"])
    assert math.isfinite(payload["profit"])
    assert math.isfinite(payload["contribution"])


async def test_markdown_cells_escape_pipes() -> None:
    positioning = await positioning_statement(
        _CONTEXT, {"target": "a|b", "need": "n", "product": "p", "benefit": "b"}
    )
    assert "| Для кого | a\\|b |" in positioning.payload["markdown"]

    matrix = await competency_matrix(
        _CONTEXT,
        {
            "role": "r",
            "criteria": [{"name": "c|d", "weight": 1}],
            "candidates": [{"name": "e|f", "scores": [5]}],
        },
    )
    markdown = matrix.payload["markdown"]
    assert "c\\|d" in markdown
    assert "e\\|f" in markdown


async def test_competency_matrix_weight_row_totals_rounded_percents() -> None:
    result = await competency_matrix(
        _CONTEXT,
        {
            "role": "r",
            "criteria": [
                {"name": "a", "weight": 1},
                {"name": "b", "weight": 1},
                {"name": "c", "weight": 1},
            ],
        },
    )
    assert "| Вес, % | 33.3 | 33.3 | 33.3 | 99.9 |" in result.payload["markdown"]
