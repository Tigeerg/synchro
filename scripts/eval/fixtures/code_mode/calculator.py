"""Simple statistics helpers used by the calculator tests."""


def average(values: list[float]) -> float:
    """Return the arithmetic mean of values."""
    return sum(values) / len(values)
