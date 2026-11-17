"""Three reviewed resolution modes; unresolved physical information stays unresolved."""
from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path

import pytest
import yaml

from backbone_contracts.cli import main
from backbone_contracts.errors import ConfigurationError
from backbone_contracts.resolution.config import load_policy, ResolutionRules, load_all_rules
from backbone_contracts.resolution.consistency import ResolutionConsistencyChecker
from backbone_contracts.resolution.engine import ResolutionEngine
from backbone_contracts.resolution.schema_index import SchemaPathIndex
from backbone_contracts.schema_registry import SchemaRegistry
from backbone_contracts.types.enums import ResolutionMode


EXAMPLES = Path(__file__).resolve().parents[1] / 'examples' / 'robot_states'


def state():
    return json.loads((EXAMPLES / 'robot_state.husky_fixed.json').read_text())


def test_reviewed_permissions_are_exact_and_fail_closed():
    expected = {
        'STRICT': ({'REQUEST_SOURCE'}, set()),
        'ASSISTED': ({'REQUEST_SOURCE'}, {'FILE_LOOKUP', 'REGISTRY_LOOKUP'}),
        'FLEXIBLE': ({'REQUEST_SOURCE', 'MARK_UNKNOWN'},
                     {'FILE_LOOKUP', 'REGISTRY_LOOKUP', 'CONSTANT', 'TEMPLATE', 'ENUM_DEFAULT'}),
    }
    for mode, (actions, methods) in expected.items():
        policy = load_policy(mode.lower())
        assert policy.allowed_actions == actions
        assert policy.allowed_methods == methods
        assert ResolutionEngine(mode, document_type='robot_state').policy.mode == mode


@pytest.mark.parametrize('mode,action,method', [
    ('STRICT', 'MARK_UNKNOWN', None),
    ('ASSISTED', 'MARK_UNKNOWN', None),
    ('ASSISTED', 'REMOVE_FIELD', None),
    ('FLEXIBLE', 'REMOVE_FIELD', None),
    ('ASSISTED', None, 'TEMPLATE'),
    ('ASSISTED', None, 'CONSTANT'),
    ('ASSISTED', None, 'ENUM_DEFAULT'),
    ('STRICT', None, 'FILE_LOOKUP'),
])
def test_cannot_escalate_permissions_via_custom_policy(tmp_path, mode, action, method):
    definition = yaml.safe_load((Path(__file__).resolve().parents[1] /
                                 'resolution' / 'policies' / (mode.lower() + '.yaml')).read_text())
    if action:
        definition['allowed_actions'].append(action)
    if method:
        definition['allowed_methods'].append(method)
    path = tmp_path / 'policy.yaml'
    path.write_text(yaml.safe_dump(definition))
    with pytest.raises(ConfigurationError):
        load_policy(path)
    injected = replace(load_policy(mode.lower()),
                       allowed_actions=set(definition['allowed_actions']),
                       allowed_methods=set(definition['allowed_methods']))
    with pytest.raises(ConfigurationError, match='Resolution configuration inconsistent'):
        ResolutionEngine(mode, document_type='robot_state', policy=injected)


def test_missing_required_status_only_flexible_can_mark_unknown():
    data = state()
    data['subsystems']['mobile_base'].pop('motion_state')
    data['subsystems']['mobile_base']['localization'].pop('status')
    data['faults'] = {}
    data['power'].pop('status')
    for mode in ('STRICT', 'ASSISTED', 'FLEXIBLE'):
        result = ResolutionEngine(mode, document_type='robot_state').resolve(data)
        if mode == 'FLEXIBLE':
            assert result.candidate['subsystems']['mobile_base']['motion_state'] == 'UNKNOWN'
            assert result.candidate['subsystems']['mobile_base']['localization']['status'] == 'UNKNOWN'
            assert result.candidate['faults']['status'] == 'UNKNOWN'
            assert result.candidate['power']['status'] == 'UNKNOWN'
        else:
            assert 'motion_state' not in result.candidate['subsystems']['mobile_base']
            assert 'status' not in result.candidate['faults']
            assert result.snapshot_outcome == 'REJECT_SNAPSHOT'
        assert data['faults'] == {}  # Candidate resolution is non-mutating.


def test_explicit_unknown_not_modified_and_never_proves_stopped():
    data = state()
    data['subsystems']['mobile_base']['motion_state'] = 'UNKNOWN'
    for mode in ('STRICT', 'ASSISTED', 'FLEXIBLE'):
        result = ResolutionEngine(mode, document_type='robot_state').resolve(data)
        assert result.candidate['subsystems']['mobile_base']['motion_state'] == 'UNKNOWN'
        assert not [a for a in result.actions if a.path == 'subsystems.mobile_base.motion_state']


def test_optional_descriptive_source_requires_opt_in(tmp_path):
    data = state()
    data.pop('status_message')
    for mode in ('STRICT', 'ASSISTED', 'FLEXIBLE'):
        assert 'status_message' not in ResolutionEngine(mode, document_type='robot_state').resolve(data).candidate
    assert 'status_message' not in ResolutionEngine('ASSISTED', document_type='robot_state').resolve(
        data, include_optional=True).candidate  # No approved file is available.
    assert 'status_message' in ResolutionEngine('FLEXIBLE', document_type='robot_state').resolve(
        data, include_optional=True).candidate
    note = tmp_path / 'registry' / 'resolution_notes' / 'status_message.json'
    note.parent.mkdir(parents=True)
    note.write_text(json.dumps({'status_message': 'Reviewed operational note'}))
    found = ResolutionEngine('ASSISTED', document_type='robot_state').resolve(
        data, include_optional=True, registry_root=tmp_path)
    assert found.candidate['status_message'] == 'Reviewed operational note'


def test_status_is_not_silently_removed_during_resolution():
    data = state()
    location = data['subsystems']['mobile_base']['localization']
    location['status'] = 'LOST'  # A stale pose must be removed by an authoritative producer.
    original_pose = location['pose']
    result = ResolutionEngine('FLEXIBLE', document_type='robot_state').resolve(data)
    assert result.candidate['subsystems']['mobile_base']['localization']['pose'] == original_pose
    assert result.snapshot_outcome == 'REJECT_SNAPSHOT'
    assert any(a.action == 'REQUEST_SOURCE' and a.path.endswith('localization.pose')
               for a in result.actions)


def test_optional_rule_cannot_hide_required_field():
    from copy import deepcopy
    rules = deepcopy(load_all_rules().rules)
    rules['robot_id']['optional'] = True
    checker = ResolutionConsistencyChecker(rules=ResolutionRules(rules))
    assert not checker.check().valid


def test_cli_explicit_optional_switch(tmp_path, capsys):
    data = state()
    data.pop('status_message')
    doc = tmp_path / 'state.json'
    doc.write_text(json.dumps(data))
    args = ['resolve', 'robot_state', str(doc), '--mode', 'FLEXIBLE']
    assert main(args) == 0
    assert 'status_message' not in json.loads(capsys.readouterr().out)['candidate']
    assert main(args + ['--include-optional']) == 0
    assert 'status_message' in json.loads(capsys.readouterr().out)['candidate']
