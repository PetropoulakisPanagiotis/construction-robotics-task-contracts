"""Load declarative check bindings; each contract supplies its required invariants."""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from types import MappingProxyType
from typing import Any, Mapping

from ...errors import ConfigurationError
from .registry import CheckRegistry


@dataclass(frozen=True)
class CheckBinding:
    """One validated rule binding; parameters cannot be changed after load."""
    binding_id: str
    check_id: str
    target: str
    when_path: str
    when_values: tuple[str, ...]
    parameters: Mapping[str, Any]

    def __post_init__(self) -> None:
        object.__setattr__(self, 'when_values', tuple(self.when_values))
        object.__setattr__(self, 'parameters', MappingProxyType(dict(self.parameters)))


def check_bindings_from_document(
    data: dict, *,
    required_bindings: Mapping[str, tuple[str, str, str, frozenset[str]]] | None = None,
    registry: CheckRegistry | None = None,
) -> tuple[CheckBinding, ...]:
    """Verify approved bindings in one already schema-validated document.

    Rejected configurations cannot replace fixed mandatory invariants.
    """

    catalog = registry or CheckRegistry()
    bindings = []
    seen = set()

    for entry in data['mathematical_checks']:
        binding_id = entry['id']
        if binding_id in seen:
            raise ConfigurationError(f'Duplicate mathematical-check binding: {binding_id}')
        seen.add(binding_id)

        catalog.get(entry['check'])  # Must be one approved, compiled Python function. #
        params = entry['parameters']
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not isfinite(v)
               for v in params.values()):
            raise ConfigurationError(f'Non-finite/non-numeric mathematical-check parameter: {binding_id}')

        bindings.append(CheckBinding(
            binding_id, entry['check'], entry['target'], entry['when']['path'],
            tuple(entry['when']['in']), MappingProxyType(dict(params)),
        ))

    selected = {b.binding_id: b for b in bindings}
    for binding_id, expected in (required_bindings or {}).items():
        actual = selected.get(binding_id)
        if (actual is None or actual.check_id != expected[0] or actual.target != expected[1]
                or actual.when_path != expected[2] or frozenset(actual.when_values) != expected[3]):
            raise ConfigurationError(f'Mandatory mathematical-check binding is missing or changed: {binding_id}')

    return tuple(bindings)
