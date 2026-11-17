"""Shared interfaces must not silently select robot_state for future contract families."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from backbone_contracts.schema_registry import SchemaRegistry
from backbone_contracts.validation.schema_validator import SchemaValidator
from backbone_contracts.resolution import PolicySelection, ResolutionEngine
from backbone_contracts.validation.robot_state_validator import RobotStateValidator

ROOT = Path(__file__).resolve().parents[1]
STATE_SCHEMA = 'robot_state.schema.json'


def state():
    return json.loads((ROOT / 'examples/robot_states/robot_state.husky_fixed.json').read_text())


def test_shared_schema_registry_requires_schema_name():
    schemas = SchemaRegistry()
    with pytest.raises(TypeError, match='name'):
        schemas.validator()
    with pytest.raises(TypeError, match='schema_name'):
        schemas.validate_errors(state())
    assert not schemas.validate_errors(state(), STATE_SCHEMA)
    assert schemas.validator(STATE_SCHEMA).is_valid(state())
    with pytest.raises(KeyError, match='Schema unavailable'):
        schemas.validator('navigation_task.schema.json')


def test_generic_schema_validator_requires_schema_name():
    validator = SchemaValidator()
    with pytest.raises(TypeError, match='schema_name'):
        validator.check(state())
    assert validator.check(state(), STATE_SCHEMA).valid
    # A contract-specific validator retains its fixed, internal schema choice.
    assert RobotStateValidator().check(state()).valid


def test_policy_selection_requires_explicit_document_type():
    with pytest.raises(TypeError, match='document_type'):
        PolicySelection('ASSISTED')
    with pytest.raises(TypeError):
        PolicySelection('STRICT', {}, 'robot_state')
    selection = PolicySelection('STRICT', {'status_message': 'ASSISTED'},
                                document_type='robot_state')
    assert selection.document_type == 'robot_state'
    assert selection.effective_mode('status_message') == 'ASSISTED'


def test_generic_resolution_engine_requires_explicit_document_type():
    with pytest.raises(TypeError, match='document_type'):
        ResolutionEngine()
    with pytest.raises(TypeError, match='document_type'):
        ResolutionEngine('ASSISTED')
    result = ResolutionEngine('ASSISTED', document_type='robot_state').resolve(state())
    assert result.snapshot_outcome == 'VALID_SNAPSHOT'
    assert result.default_mode == 'ASSISTED'


def test_shared_interfaces_do_not_default_to_robot_state_on_bad_identity():
    from backbone_contracts.errors import ConfigurationError
    with pytest.raises(ConfigurationError, match='Unsupported resolution document type'):
        PolicySelection('ASSISTED', document_type='navigation_task')
    with pytest.raises(ConfigurationError, match='Unsupported resolution document type'):
        ResolutionEngine(document_type='navigation_task')
