"""Fixed catalog of reviewed mathematical-check functions.

Adding an ID requires a Python implementation, metadata and schema-validated
parameters. A YAML check ID is never imported or evaluated as Python source.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Callable, Mapping

from ...types.enums import MathematicalCheck

from ...errors import ConfigurationError
from .geometry import check_quaternion_unit_norm, check_rotation_matrix_so3
from .motion import check_stopped_velocity_consistency
from .registry_types import CheckOutcome


@dataclass(frozen=True)
class CheckDefinition:
    """One approved check and its existing report codes/context requirements."""
    check_id: str
    description: str
    function: Callable[..., CheckOutcome]
    fail_code: str
    unknown_code: str
    context_parameters: Mapping[str, str] = field(default_factory=dict)
    finding_suffix: str = ''
    unknown_blocking: bool = True

    def __post_init__(self) -> None:
        # Function argument -> context attribute; no implicit prefix rewriting. #
        if any(not isinstance(k, str) or not isinstance(v, str) or not k or not v
               for k, v in self.context_parameters.items()):
            raise ConfigurationError('Check context parameters must map nonempty names')
        object.__setattr__(self, 'context_parameters', MappingProxyType(dict(self.context_parameters)))


_CATALOG: Mapping[str, CheckDefinition] = MappingProxyType({
    MathematicalCheck.QUATERNION_UNIT_NORM.value: CheckDefinition(
        MathematicalCheck.QUATERNION_UNIT_NORM.value, 'Quaternion norm is one within tolerance',
        check_quaternion_unit_norm, 'STATE.QUATERNION_NORM',
        'MATH.QUATERNION_UNAVAILABLE',
    ),
    MathematicalCheck.ROTATION_MATRIX_SO3.value: CheckDefinition(
        MathematicalCheck.ROTATION_MATRIX_SO3.value, 'Rotation matrix is orthonormal with determinant +1',
        check_rotation_matrix_so3, 'MATH.ROTATION_MATRIX_SO3',
        'MATH.ROTATION_MATRIX_UNAVAILABLE',
    ),
    MathematicalCheck.STOPPED_VELOCITY_CONSISTENCY.value: CheckDefinition(
        MathematicalCheck.STOPPED_VELOCITY_CONSISTENCY.value, 'STOPPED agrees with measured base velocity',
        check_stopped_velocity_consistency, 'STATE.STOPPED_VELOCITY_MISMATCH',
        'STATE.STOPPED_UNVERIFIED',
        {'linear_tolerance_mps': 'stopped_linear_tolerance_mps',
         'angular_tolerance_radps': 'stopped_angular_tolerance_radps'},
        '.velocity', False,
    ),
})


class CheckRegistry:
    """Read-only list of supported checks, with no dynamic imports."""

    def __init__(self, definitions: Mapping[str, CheckDefinition] | None = None):
        selected = dict(_CATALOG if definitions is None else definitions)
        if any(key != entry.check_id or not callable(entry.function)
               for key, entry in selected.items()):
            raise ConfigurationError('Invalid mathematical-check registration')
        self.definitions = MappingProxyType(selected)

    def list_checks(self) -> tuple[CheckDefinition, ...]:
        return tuple(self.definitions[key] for key in sorted(self.definitions))

    def get(self, check_id: str) -> CheckDefinition:
        try:
            return self.definitions[check_id]
        except (KeyError, TypeError) as exc:
            raise ConfigurationError(f'Unregistered mathematical check: {check_id}') from exc
