"""New contract binding/dispatch tests. Future families stay fail-closed."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pytest

from backbone_contracts.errors import ConfigurationError
from backbone_contracts.resolution import ResolutionEngine
from backbone_contracts.resolution.config import (
    PolicySelection, ResolutionRules, load_all_rules, validate_policy_selection,
)
from backbone_contracts.resolution.consistency import ResolutionConsistencyChecker
from backbone_contracts.resolution.contracts import get_contract
from backbone_contracts.resolution.contracts.robot_state import ROBOT_STATE
from backbone_contracts.resolution.trusted_sources import TrustedSources
from backbone_contracts.validation.robot_state_validator import RobotStateValidator

ROOT = Path(__file__).resolve().parents[1]
FUTURE = ('navigation_maps', 'navigation_task', 'transport_task', 'inspection_task')


def example():
    return json.loads((ROOT / 'examples' / 'robot_states' / 'robot_state.husky_fixed.json').read_text())


def test_robot_state_binding_reuses_existing_validator_and_rules():
    assert get_contract('robot_state') is ROBOT_STATE
    assert ROBOT_STATE.validator_factory is RobotStateValidator
    assert ROBOT_STATE.schema_name == 'robot_state.schema.json'
    assert load_all_rules().schema_name == ROBOT_STATE.schema_name
    assert load_all_rules().document_type == 'robot_state'
    assert len(ROBOT_STATE.rule_modules) == 7


@pytest.mark.parametrize('document_type', FUTURE)
def test_future_contracts_are_reserved_not_implicitly_executable(document_type):
    with pytest.raises(ConfigurationError, match='Unsupported resolution document type'):
        get_contract(document_type)
    with pytest.raises(ConfigurationError):
        ResolutionEngine(document_type=document_type)
    with pytest.raises(ConfigurationError):
        TrustedSources(document_type=document_type)
    with pytest.raises(ConfigurationError):
        PolicySelection(default_mode='ASSISTED', document_type=document_type)
    with pytest.raises(ConfigurationError):
        ResolutionConsistencyChecker(document_type=document_type)


def test_shared_engine_uses_explicit_robot_state_binding():
    original = example()
    output = ResolutionEngine(mode='ASSISTED', document_type='robot_state').resolve(original)
    positional_mode = ResolutionEngine('ASSISTED', document_type='robot_state').resolve(original)
    assert output.to_dict() == positional_mode.to_dict()
    assert output.default_mode == 'ASSISTED'
    assert output.candidate['robot_id'] == original['robot_id']
    assert original == example()  # resolution does not mutate input


def test_reject_wrong_rule_binding_and_policy_family():
    existing = load_all_rules()
    invalid = ResolutionRules(deepcopy(existing.rules), 'transport_task', 'transport_task.schema.json')
    with pytest.raises(ConfigurationError, match='rules document type/schema mismatch'):
        ResolutionEngine(rules=invalid, document_type='robot_state')
    with pytest.raises(ConfigurationError, match='rules document type/schema mismatch'):
        ResolutionConsistencyChecker(rules=invalid)


def test_custom_policy_uses_same_schema_index():
    selection = PolicySelection(default_mode='STRICT', overrides={
        'status_message': 'ASSISTED'
    }, document_type='robot_state')
    validate_policy_selection(selection)
    candidate = example()
    candidate.pop('status_message', None)
    output = ResolutionEngine(policy_selection=selection, document_type='robot_state').resolve(
        candidate, include_optional=True)
    assert output.policy_decisions
    assert output.default_mode == 'STRICT'
    assert output.snapshot_outcome in {'VALID_SNAPSHOT', 'REJECT_SNAPSHOT'}


def test_disabled_map_and_zone_providers_not_installed():
    from backbone_contracts.resolution.providers import HANDLERS
    assert set(HANDLERS) == {
        'REGISTRY_LOOKUP', 'FILE_LOOKUP', 'CONSTANT', 'TEMPLATE', 'ENUM_DEFAULT'
    }
    from backbone_contracts.resolution.providers import maps, zones
    assert not hasattr(maps, 'resolve')
    assert not hasattr(zones, 'resolve')
