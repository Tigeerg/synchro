from __future__ import annotations

from app.services.ai.pricing import estimate_cost_rub, safe_estimate_cost_rub

PRICES = {"gemini-3.8-flash": (165.0, 825.0)}


def test_cost_is_calculated_per_million_tokens() -> None:
    cost = estimate_cost_rub("gemini-3.8-flash", 1_000_000, 1_000_000, PRICES)
    assert cost == 990.0


def test_unknown_model_costs_zero_but_falls_back_to_requested_model() -> None:
    assert estimate_cost_rub("unknown", 1_000_000, 0, PRICES) == 0.0
    assert (
        estimate_cost_rub(
            "google/gemini-3.8-flash",
            1_000_000,
            0,
            PRICES,
            fallback_model="gemini-3.8-flash",
        )
        == 165.0
    )


def test_empty_or_malformed_price_table_never_breaks_accounting() -> None:
    assert estimate_cost_rub("gemini-3.8-flash", 1_000_000, 1_000_000, {}) == 0.0
    assert estimate_cost_rub("gemini-3.8-flash", 1_000_000, 0, {"gemini-3.8-flash": ()}) == 0.0


def test_safe_cost_falls_back_to_zero_on_non_numeric_price() -> None:
    prices = {"gemini-3.8-flash": ("oops", 1)}
    assert safe_estimate_cost_rub("gemini-3.8-flash", 1_000_000, 1_000_000, prices) == 0.0
