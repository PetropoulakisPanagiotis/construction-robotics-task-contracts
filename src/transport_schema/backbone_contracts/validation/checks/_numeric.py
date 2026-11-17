"""Finite float inputs for numerical checks; reject booleans and conversion overflow."""
from __future__ import annotations

from math import isfinite
from typing import Any, Iterable


def finite_numbers(values: Iterable[Any]) -> tuple[float, ...] | None:
    values = tuple(values)
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) for value in values):
        return None
    try:
        converted = tuple(float(value) for value in values)
    except OverflowError:
        return None
    return converted if all(isfinite(value) for value in converted) else None
