"""
Transactional dict-backed document base; no silent schema field loss.
"""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any, Mapping, Protocol

from .errors import ContractValidationError
from .storage.json_codec import strict_json_dumps
from .validation.result import ValidationReport

_MISSING = object()


# FIELD PATHS: parse simple dotted object paths; no array-index grammar.  #
# Example: subsystems.mobile_base.motion_state -> nested dictionary keys. #
def _parts(path: str) -> list[str]:
    if not isinstance(path, str) or not path or any(not p for p in path.split('.')):
        raise ValueError(f'Invalid dotted path: {path!r}')
    return path.split('.')


# JSON Pointer paths support arrays without changing existing dotted semantics. #
# /sensors/0/type and /zones/ZONE/extent/footprint_xy_m/- are examples.  #
def _pointer_parts(path: str) -> list[str]:
    if path == '' or not path.startswith('/'):
        raise ValueError('JSON Pointer must start with / and select a field')
    pieces = []
    for token in path[1:].split('/'):
        # RFC 6901 requires only ~0 and ~1 escapes, in this order. #
        import re
        if re.search(r'~(?![01])', token):
            raise ValueError(f'Invalid JSON Pointer escape: {token!r}')
        pieces.append(token.replace('~1', '/').replace('~0', '~'))
    return pieces


def _index(token: str, length: int, *, append: bool = False) -> int:
    if append and token == '-':
        return length
    if not token.isascii() or not token.isdecimal() or (len(token) > 1 and token[0] == '0'):
        raise ValueError(f'Invalid array index: {token!r}')
    index = int(token)
    invalid = index > length if append else index >= length
    if invalid:
        raise IndexError(f'Array index outside bounds: {token}')
    return index


def _pointer_parent(doc: dict[str, Any], path: str, *, create: bool = False):
    tokens = _pointer_parts(path)
    current: Any = doc
    for i, token in enumerate(tokens[:-1]):
        if isinstance(current, dict):
            if token not in current:
                if not create:
                    raise KeyError(path)
                next_token = tokens[i + 1]
                current[token] = [] if (next_token == '-' or next_token.isdecimal()) else {}
            current = current[token]
        elif isinstance(current, list):
            current = current[_index(token, len(current))]
        else:
            raise TypeError(f'Cannot descend through non-container: {token!r}')
    return current, tokens[-1]


# Read either a dotted field or an explicit RFC 6901 JSON Pointer. #
def get_path(doc: Mapping[str, Any], path: str, default: Any = None) -> Any:
    cur: Any = doc
    parts = _pointer_parts(path) if path.startswith('/') else _parts(path)
    for part in parts:
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif path.startswith('/') and isinstance(cur, list):
            try:
                cur = cur[_index(part, len(cur))]
            except (IndexError, ValueError):
                return default
        else:
            return default
    return deepcopy(cur)


# Set a dotted object key or JSON Pointer array position. #
def set_path(doc: dict[str, Any], path: str, value: Any, *,
             create: bool = True, insert_list: bool = False) -> None:
    if path.startswith('/'):
        current, key = _pointer_parent(doc, path, create=create)
        if isinstance(current, dict):
            if not create and key not in current:
                raise KeyError(path)
            current[key] = deepcopy(value)
        elif isinstance(current, list):
            idx = _index(key, len(current), append=create or insert_list)
            if insert_list or idx == len(current):
                current.insert(idx, deepcopy(value))
            else:
                current[idx] = deepcopy(value)
        else:
            raise TypeError(f'Parent is not a container: {path}')
        return
    cur = doc
    chunks = _parts(path)
    for part in chunks[:-1]:
        if part not in cur:
            if not create:
                raise KeyError(path)
            cur[part] = {}
        if not isinstance(cur[part], dict):
            raise TypeError(f'Cannot descend through non-object at {part!r}')
        cur = cur[part]
    if not create and chunks[-1] not in cur:
        raise KeyError(path)
    cur[chunks[-1]] = deepcopy(value)


# Delete one existing dotted field or JSON Pointer member/array element. #
def delete_path(doc: dict[str, Any], path: str) -> None:
    if path.startswith('/'):
        current, key = _pointer_parent(doc, path)
        if isinstance(current, dict):
            del current[key]
        elif isinstance(current, list):
            del current[_index(key, len(current))]
        else:
            raise TypeError(f'Parent is not a container: {path}')
        return
    cur = doc
    chunks = _parts(path)
    for part in chunks[:-1]:
        if part not in cur or not isinstance(cur[part], dict):
            raise KeyError(path)
        cur = cur[part]
    if chunks[-1] not in cur:
        raise KeyError(path)
    del cur[chunks[-1]]


# VALIDATOR PROTOCOL: contract-specific validators provide the report API. #
class ContractValidator(Protocol):
    """Minimal validation interface used by a contract-specific model."""

    def check(self, data: Mapping[str, Any], *, context: Any = None) -> ValidationReport:
        ...


# CONTRACT MODEL: validator-independent, offline JSON document editing.      #
# Changes are transactional: validate the candidate before committing it.    #
# The model does not publish robot snapshots or advance sequence/timestamps. #
class ContractModel:
    """Validator-agnostic, transactionally editable JSON contract instance.

    A validator must be supplied explicitly. Concrete models such as RobotState
    own their schema choice, validator construction and context semantics.
    """

    schema_name: str | None = None

    # Initialize with an explicit validator and optionally bound context. #
    def __init__(self, data: Mapping[str, Any], *,
                 validator: ContractValidator | None = None,
                 validate: bool = True,
                 source_path: str | Path | None = None,
                 context: Any = None):
        if not isinstance(data, dict):
            raise TypeError('Expected a JSON object')

        # Fail early on nonfinite numbers and non-JSON Python objects. #
        strict_json_dumps(data)
        self._data = deepcopy(data)
        if validator is None:
            raise TypeError('ContractModel requires an explicit validator; '
                            'concrete contract models must provide their own')
        self._validator = validator

        # Context remains bound across edits, clones and saves. #
        self._bound_context = deepcopy(context) if context is not None else None
        self.source_path = Path(source_path) if source_path is not None else None
        if validate:
            self.assert_valid()

    # Build a model from a mapping using the same explicit validation contract. #
    @classmethod
    def from_dict(cls, data: Mapping[str, Any], *,
                  validator: ContractValidator | None = None,
                  validate: bool = True, context: Any = None) -> 'ContractModel':
        return cls(data, validator=validator, validate=validate, context=context)

    # Return a defensive copy, not a mutable reference to internal state. #
    def to_dict(self) -> dict[str, Any]:
        return deepcopy(self._data)

    # Clone the document while preserving its validator and bound context. #
    def clone(self) -> 'ContractModel':
        return type(self)(
            self._data,
            validator=self._validator,
            source_path=self.source_path,
            context=self._bound_context,
        )

    # Read optional or required values through the shared dotted-path helpers. #
    def get_value(self, path: str, default: Any = None) -> Any:
        return get_path(self._data, path, default)

    def require_value(self, path: str) -> Any:
        result = get_path(self._data, path, _MISSING)
        if result is _MISSING:
            raise KeyError(path)
        return result

    # Bound validation context cannot be silently replaced or weakened. #
    def _effective_context(self, context: Any = None) -> Any:
        """Prevent a bound validator context being silently replaced or weakened.

        An explicitly different context requires a fresh model binding, not an
        incidental edit. This applies to all contract types, not only robots.
        """
        if self._bound_context is not None:
            if context is not None and context != self._bound_context:
                raise ValueError('Cannot override a bound validation context; '
                                 'create a separately validated model for a new context')
            return self._bound_context
        return context

    # Bind a previously absent context only after successful validation. #
    def _bind_after_success(self, context: Any) -> None:
        if self._bound_context is None and context is not None:
            self._bound_context = deepcopy(context)

    # VALIDATE: check the current document without editing it. #
    def validate(self, *, context: Any = None) -> ValidationReport:
        return self._validator.check(
            self._data, context=self._effective_context(context),
        )

    def assert_valid(self, *, context: Any = None) -> None:
        report = self.validate(context=context)
        if not report.valid:
            raise ContractValidationError(report)

    # UPDATE: apply all edits to a candidate, then commit only if valid. #
    def update(self, changes: Mapping[str, Any], *,
               context: Any = None, create: bool = True) -> None:
        """Transactional dotted-path edit; original remains intact on failure.

        'sequence' and 'timestamp' are *not* advanced automatically. This is
        an OFFLINE document edit, not the physical snapshot publication API.
        """
        if not isinstance(changes, Mapping):
            raise TypeError('changes must be a mapping of dotted paths to values')

        candidate = deepcopy(self._data)
        for path, value in changes.items():
            set_path(candidate, path, value, create=create)

        strict_json_dumps(candidate)
        report = self._validator.check(
            candidate, context=self._effective_context(context),
        )
        if not report.valid:
            raise ContractValidationError(report)
        self._data = candidate
        self._bind_after_success(context)

    def apply_patch(self, operations: list[dict[str, Any]], *, context: Any = None) -> None:
        """Atomically apply validated JSON Patch operations to this model.

        One failed test, structural error, or local check leaves the model intact.
        This edits an offline document, not a registered execution snapshot.
        """
        from .storage.json_patch import apply_patch

        candidate = apply_patch(self._data, operations)
        if hasattr(self, '_assert_local_candidate'):
            self._assert_local_candidate(candidate)
        report = self._validator.check(candidate, context=self._effective_context(context))
        if not report.valid:
            raise ContractValidationError(report)
        self._data = candidate
        self._bind_after_success(context)

    # Convenience methods reuse the same transactional update checks. #
    def set_value(self, path: str, value: Any, *, create: bool = True) -> None:
        self.update({path: value}, create=create)

    def delete_value(self, path: str) -> None:
        candidate = deepcopy(self._data)
        delete_path(candidate, path)
        report = self._validator.check(
            candidate, context=self._effective_context(),
        )
        if not report.valid:
            raise ContractValidationError(report)
        self._data = candidate

    def with_updates(self, changes: Mapping[str, Any]) -> 'ContractModel':
        result = self.clone()
        result.update(changes)
        return result
