"""Schema-compatible JSON fixtures from the top-level examples directory."""
from __future__ import annotations

import json
from importlib import resources
from pathlib import Path
from typing import Any

from ..models.schema_contract import SchemaBindingValidator
from ..storage.contract_catalog import CONTRACT_TYPES
from ..storage.json_codec import strict_json_loads
from ..storage.json_store import JsonStore


def example_catalog() -> dict[str, dict[str, str]]:
    data = resources.files('examples').joinpath('catalog.json')
    return json.loads(data.read_text(encoding='utf-8'))['examples']


def example_document(name: str) -> tuple[dict[str, Any], dict[str, str]]:
    metadata = example_catalog()[name]
    source = resources.files('examples').joinpath(metadata['path'])
    return strict_json_loads(source.read_text(encoding='utf-8')), metadata


def copy_example(name: str, target: Path, *, expected_family: str | None = None,
) -> dict[str, str]:
    document, entry = example_document(name)
    family = entry['family']
    if expected_family is not None and family != expected_family:
        raise ValueError(f'Example {name} belongs to {family}, not {expected_family}')
    if entry['status'] != 'SCHEMA_VALID':
        raise ValueError('Only schema-compatible examples are distributed')
    if family == 'robot_state':
        from ..models.robot_state import RobotState
        from ..validation.robot_state_validator import RobotStateValidator
        validator = RobotStateValidator()
        RobotState(document)
    elif family in CONTRACT_TYPES:
        validator = SchemaBindingValidator(CONTRACT_TYPES[family][0].schema_name)
        model = CONTRACT_TYPES[family][0](document, validator=validator)
        if hasattr(model, 'check_local') and not model.check_local().valid:
            raise ValueError('Example fails local checks; refusing to create a draft')
    else:
        from ..models.json_draft import DraftValidator
        validator = DraftValidator()
    JsonStore(validator).save(target, document)
    return {'example': name, 'family': family, 'path': str(target),
            'validation_scope': 'STRUCTURAL_AND_LOCAL' if family in CONTRACT_TYPES or family == 'robot_state'
            else 'SYNTAX_ONLY_UNVALIDATED', 'runtime_admission': 'NOT_ASSESSED'}
