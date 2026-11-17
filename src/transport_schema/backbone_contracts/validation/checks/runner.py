"""Execute approved mathematical checks and append existing validation findings.

The runner never edits candidate documents or writes state. Missing check inputs
are UNKNOWN, not PASS; the caller owns acceptance/admission decisions.
"""
from __future__ import annotations

from typing import Any, Mapping

from ...types.enums import CheckStatus, Severity

from ..result import ValidationReport
from ...errors import ConfigurationError
from .config import CheckBinding
from .registry import CheckRegistry

_MISSING = object()


def _value_at(document: Mapping[str, Any], path: str) -> Any:
    """Resolve a dot path without evaluating code or synthesizing missing fields."""
    value: Any = document
    for key in path.split('.'):
        if not isinstance(value, Mapping) or key not in value:
            return _MISSING
        value = value[key]
    return value


class CheckRunner:
    """Run schema-validated bindings using only fixed registry implementations."""

    def __init__(self, bindings: tuple[CheckBinding, ...], *, registry: CheckRegistry | None = None):
        self.bindings = bindings
        self.registry = registry or CheckRegistry()

    def run_one(self, binding_id: str, state: Mapping[str, Any], *,
                context: Any, report: ValidationReport) -> None:
        """Run a named binding when its activation condition is satisfied."""
        binding = next((b for b in self.bindings if b.binding_id == binding_id), None)
        if binding is None:
            raise ValueError(f'Mathematical check binding is missing: {binding_id}')

        condition = _value_at(state, binding.when_path)
        if condition is _MISSING or condition not in binding.when_values:
            return

        definition = self.registry.get(binding.check_id)
        target = _value_at(state, binding.target)
        path = binding.target + definition.finding_suffix

        # Absence of a required value must never be reported as success. #
        if target is _MISSING:
            report.add('semantic', Severity.UNKNOWN.value, definition.unknown_code,
                       f'Mathematical-check input unavailable: {binding.target}', path, True)
            return

        parameters = dict(binding.parameters)
        for parameter, attribute in definition.context_parameters.items():
            if parameter in parameters:
                raise ConfigurationError(f'Check parameter also supplied by context: {parameter}')
            try:
                parameters[parameter] = getattr(context, attribute)
            except AttributeError as exc:
                raise ConfigurationError(f'Missing check context attribute: {attribute}') from exc

        outcome = definition.function(target, **parameters)
        if outcome.status == CheckStatus.PASS.value:
            return

        if outcome.status == CheckStatus.FAIL.value:
            report.add('semantic', Severity.ERROR.value, definition.fail_code, outcome.message, path, True)
        elif outcome.status == CheckStatus.UNKNOWN.value:
            report.add('semantic', Severity.UNKNOWN.value, definition.unknown_code, outcome.message,
                       path, definition.unknown_blocking)
        else:
            raise ValueError(f'Unsupported mathematical check outcome: {outcome.status}')

    def run_extensions(self, state: Mapping[str, Any], *, context: Any,
                       report: ValidationReport,
                       excluded_bindings: frozenset[str] = frozenset()) -> None:
        """Run configured bindings except those explicitly scheduled by the caller."""
        for binding in self.bindings:
            if binding.binding_id not in excluded_bindings:
                self.run_one(binding.binding_id, state, context=context, report=report)
