"""Shared CLI handler interface, typed results, and strict value parsing."""
from __future__ import annotations

import argparse
import json
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from ..errors import DocumentParseError


@dataclass(frozen=True)
class CliResult:
    exit_code: int
    output: Any = None


class ContractCliHandler(ABC):
    """CLI adapter for an implemented contract family."""

    contract_type: str

    @abstractmethod
    def add_arguments(self, command: str, parser: argparse.ArgumentParser) -> None:
        """Register the supported command-specific options."""

    @abstractmethod
    def validation_context(self, args: argparse.Namespace) -> tuple[Any, Any, str]:
        """Return (validator, runtime context, validation scope)."""

    @abstractmethod
    def execute(self, command: str, args: argparse.Namespace) -> CliResult:
        """Run an offline command with no robot actuation."""


# CLI VALUE PARSER: parse JSON without losing duplicate-key or nonfinite errors. #
# Example: --string forces literal text; --json requires valid JSON input.       #
def parse_cli_value(value: str, *, force_json: bool = False,
                    force_string: bool = False) -> Any:
    if force_string:
        return value

    try:
        # Reject duplicate object keys rather than silently replacing values. #
        def pairs(items):
            result = {}
            for key, val in items:
                if key in result:
                    raise DocumentParseError(f'Duplicate JSON key: {key}')
                result[key] = val
            return result

        # Reject non-standard JSON constants such as NaN and Infinity. #
        def bad(x):
            raise DocumentParseError(f'Invalid JSON constant: {x}')

        parsed = json.loads(value, object_pairs_hook=pairs, parse_constant=bad)
    except json.JSONDecodeError as exc:
        if force_json:
            raise DocumentParseError(f'--json requires valid JSON: {exc}') from exc
        return value

    # Reject numbers like 1e400 that Python would parse as infinity. #
    try:
        json.dumps(parsed, allow_nan=False)
    except ValueError as exc:
        raise DocumentParseError(f'Nonfinite JSON value: {exc}') from exc
    return parsed


