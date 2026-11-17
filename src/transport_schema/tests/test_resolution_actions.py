"""Fixed built-in action handlers and engine dispatch, without compatibility aliases."""

from types import MappingProxyType
import json
from pathlib import Path

import pytest

from backbone_contracts.resolution.actions import (
    ACTION_HANDLERS, ALLOWED_ACTIONS, mark_unknown, remove_field, request_source,
)
from backbone_contracts.resolution.engine import ResolutionEngine


def test_fixed_action_registry_is_complete_immutable_and_callable():
    assert isinstance(ACTION_HANDLERS, MappingProxyType)
    assert ALLOWED_ACTIONS == frozenset({'MARK_UNKNOWN', 'REMOVE_FIELD', 'REQUEST_SOURCE'})
    assert set(ACTION_HANDLERS) == ALLOWED_ACTIONS
    assert all(callable(handler) for handler in ACTION_HANDLERS.values())
    with pytest.raises(TypeError):
        ACTION_HANDLERS['INJECTED'] = lambda *_: None


def test_mark_unknown_mutates_only_target_and_preserves_uncertainty():
    candidate = {'faults': {'status': 'INVALID'}, 'other': 42}
    effect = mark_unknown(candidate, 'faults.status')
    assert candidate == {'faults': {'status': 'UNKNOWN'}, 'other': 42}
    assert (effect.outcome, effect.source) == ('APPLIED', 'SYSTEM_EXPLICIT_UNKNOWN')


def test_remove_field_preserves_siblings():
    candidate = {'subsystems': {'mobile_base': {'localization': {'pose': {'x': 1}, 'status': 'LOST'}}}}
    effect = remove_field(candidate, 'subsystems.mobile_base.localization.pose')
    assert candidate['subsystems']['mobile_base']['localization'] == {'status': 'LOST'}
    assert (effect.outcome, effect.source) == ('APPLIED', 'POLICY')


def test_request_source_does_not_modify_candidate():
    candidate = {'robot_id': 'example'}
    effect = request_source(candidate, 'attachments')
    assert candidate == {'robot_id': 'example'}
    assert (effect.outcome, effect.source) == ('REQUIRED_SOURCE', 'SOURCE_REQUIRED')


def test_action_registry_and_json_schemas_agree():
    root = Path(__file__).resolve().parents[1]
    policy = json.loads((root/'schema/resolution/resolution_policy.schema.json').read_text())
    rules = json.loads((root/'schema/resolution/resolution_rules.schema.json').read_text())
    # Action names must stay aligned with config schemas, but their implementations
    # are defined only in the fixed Python action registry.
    def collect_enums(obj):
        if isinstance(obj, dict):
            if isinstance(obj.get('enum'), list):
                yield obj['enum']
            for val in obj.values():
                yield from collect_enums(val)
        elif isinstance(obj, list):
            for val in obj:
                yield from collect_enums(val)
    assert any(set(items)==ALLOWED_ACTIONS for items in collect_enums(policy))
    assert any(set(items)=={'REMOVE_FIELD', 'REQUEST_SOURCE'} for items in collect_enums(rules))
