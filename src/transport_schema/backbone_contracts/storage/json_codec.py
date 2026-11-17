"""
Pure strict JSON parser/serializer without runtime validator imports.
"""
import json
import math
from typing import Any, Mapping

from ..errors import DocumentParseError

def _unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}

    for key, val in pairs:
        if key in out:
            raise DocumentParseError(f"Duplicate JSON key: {key}")
        out[key] = val

    return out

# Only when NaN, +- Inf #
def _bad_constant(value: str):
    raise DocumentParseError(f"Non-JSON numeric constant: {value}")

def _finite_float(value: str) -> float:
    parsed = float(value)
    if not math.isfinite(parsed):
        raise DocumentParseError(f"Nonfinite/overflow JSON number: {value}")
    return parsed


def strict_json_value_loads(text: str) -> Any:
    """Parse any JSON value with duplicate-key/nonfinite-number rejection."""
    try:
        value = json.loads(text, object_pairs_hook=_unique_pairs,
                           parse_constant=_bad_constant, parse_float=_finite_float)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise DocumentParseError(str(exc)) from exc

    return value


def strict_json_loads(text: str) -> dict[str, Any]:
    value = strict_json_value_loads(text)
    if not isinstance(value, dict):
        raise DocumentParseError("Top-level JSON must be an object")
    return value

def strict_json_dumps(value: Mapping[str, Any]) -> str:
    try:
        return json.dumps(value, indent=2, ensure_ascii=False,
                          allow_nan=False, sort_keys=False) + "\n"
    except (ValueError, TypeError, OverflowError) as exc:
        raise DocumentParseError(f"Not serializable as strict JSON: {exc}") from exc
