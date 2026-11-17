"""Offline RFC 6902 subset: atomic add, remove, replace, and test operations.

Only JSON Pointer paths are accepted; moves/copies are intentionally omitted.
No operation can verify a robot, transform, map or physical task outcome.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping, Sequence

from ..base import _pointer_parent, delete_path, get_path, set_path
from .json_codec import strict_json_dumps


_MISSING = object()


def apply_patch(document: Mapping[str, Any], operations: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    if not isinstance(operations, list) or not operations:
        raise ValueError('Patch must be a nonempty JSON array')
    candidate = deepcopy(document)
    for index, operation in enumerate(operations):
        if not isinstance(operation, dict):
            raise ValueError(f'Patch operation {index} must be an object')
        action = operation.get('op')
        path = operation.get('path')
        if action not in ('add', 'remove', 'replace', 'test') or not isinstance(path, str):
            raise ValueError(f'Unsupported operation or path at patch index {index}')
        if not path.startswith('/'):
            raise ValueError('Patch paths must be RFC 6901 JSON Pointers')
        if action in ('add', 'replace', 'test') and 'value' not in operation:
            raise ValueError(f'Patch {action} requires value')
        if action in ('remove', 'test', 'replace'):
            old = get_path(candidate, path, _MISSING)
            if old is _MISSING:
                raise KeyError(f'Patch path missing: {path}')
            if action == 'test':
                if old != operation['value'] or type(old) is not type(operation['value']):
                    raise ValueError(f'Patch test failed: {path}')
                continue
        if action == 'remove':
            delete_path(candidate, path)
        else:
            if action == 'add':
                _pointer_parent(candidate, path)  # RFC 6902 requires an existing parent. #
            set_path(candidate, path, operation['value'],
                     create=action == 'add', insert_list=action == 'add')
    strict_json_dumps(candidate)
    return candidate
