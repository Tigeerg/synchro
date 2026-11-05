from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence

logger = logging.getLogger(__name__)

Price = tuple[float, float]


def estimate_cost_rub(
    model: str,
    input_tokens: int,
    output_tokens: int,
    prices: Mapping[str, Sequence[float]],
    *,
    fallback_model: str | None = None,
) -> float:
    """Calculate cost from a caller-supplied table in RUB per 1M tokens.

    Prices are configuration, not code: each provider has its own catalogue, so the
    table is passed in by the provider instance. Unknown models cost 0.
    """
    prompt_price, completion_price = _lookup(prices, model)
    if not prompt_price and not completion_price and fallback_model:
        prompt_price, completion_price = _lookup(prices, fallback_model)
    cost = (input_tokens / 1_000_000) * prompt_price + (
        output_tokens / 1_000_000
    ) * completion_price
    return round(cost, 6)


def safe_estimate_cost_rub(
    model: str,
    input_tokens: int,
    output_tokens: int,
    prices: Mapping[str, Sequence[float]],
    *,
    fallback_model: str | None = None,
) -> float:
    """Account for usage even when an operator supplied a broken price entry."""
    try:
        return estimate_cost_rub(
            model,
            input_tokens,
            output_tokens,
            prices,
            fallback_model=fallback_model,
        )
    except (TypeError, ValueError):
        logger.warning("ignored malformed AI price entry for model %s", model)
        return 0.0


def _lookup(prices: Mapping[str, Sequence[float]], model: str) -> Price:
    value = prices.get(model)
    if not value or len(value) < 2:
        return (0.0, 0.0)
    return (float(value[0]), float(value[1]))
