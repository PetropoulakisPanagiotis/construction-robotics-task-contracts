"""
Fixed, non-configurable field-resolution actions; no robot commands or I/O.
"""
from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Mapping
from types import MappingProxyType
from typing import Any, Callable

from ..types.enums import ResolutionAction, ResolutionActionOutcome

from ..base import delete_path, set_path


@dataclass(frozen=True)
class ActionEffect:
    # Outcome metadata; ResolutionEngine owns the policy/audit record. #
    outcome: str
    source: str
    note: str


# ACTION: record explicit uncertainty, never invent a measurement. #
# Example: missing faults.status -> "UNKNOWN" (when authorized).   #
def mark_unknown(candidate: dict[str, Any], path: str) -> ActionEffect:
    set_path(candidate, path, 'UNKNOWN', create=True)
    return ActionEffect(ResolutionActionOutcome.APPLIED.value, 'SYSTEM_EXPLICIT_UNKNOWN',
                        'Recorded unknown status; not a physical measurement')


# ACTION: remove a field whose presence is invalid under a checked rule. #
# Example: localization.pose when localization.status is LOST.           #
def remove_field(candidate: dict[str, Any], path: str) -> ActionEffect:
    delete_path(candidate, path)
    return ActionEffect(ResolutionActionOutcome.APPLIED.value, 'POLICY', 'Removed invalid current-state field')


# ACTION: request authoritative data; never fabricate or change a field. #
def request_source(candidate: dict[str, Any], path: str) -> ActionEffect:
    return ActionEffect(ResolutionActionOutcome.REQUIRED_SOURCE.value, 'SOURCE_REQUIRED',
                        'Obtain from a trusted source; not filled automatically')


# Fixed Python registry: YAML selects a name, never executable code. #
# This is the single source of truth for supported built-in actions. #
ACTION_HANDLERS: Mapping[str, Callable[[dict[str, Any], str], ActionEffect]] = MappingProxyType({
    ResolutionAction.MARK_UNKNOWN.value: mark_unknown,
    ResolutionAction.REMOVE_FIELD.value: remove_field,
    ResolutionAction.REQUEST_SOURCE.value: request_source,
})
ALLOWED_ACTIONS = frozenset(ACTION_HANDLERS)
