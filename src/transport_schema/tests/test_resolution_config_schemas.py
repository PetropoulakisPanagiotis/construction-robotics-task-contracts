"""Central JSON Schema grammar plus unchanged Python safety-boundary regression tests."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pytest
import yaml

from backbone_contracts.errors import ConfigurationError
from backbone_contracts.resolution.config import load_all_rules, load_policy, load_rules
from backbone_contracts.resolution.contracts.robot_state import ROBOT_STATE
from backbone_contracts.resolution.consistency import ResolutionConsistencyChecker
from backbone_contracts.resolution.engine import ResolutionEngine
from backbone_contracts.schema_registry import SchemaRegistry

ROOT = Path(__file__).resolve().parents[1]


def check_schema(document, name):
    return SchemaRegistry().validate_errors(document, name)


def write_yaml(tmp_path, name, document):
    file = tmp_path / name
    file.write_text(yaml.safe_dump(document, sort_keys=False), encoding='utf-8')
    return file


def good_policy():
    return yaml.safe_load((ROOT/'resolution/policies'/'assisted.yaml').read_text())


def good_rules():
    return yaml.safe_load((ROOT/'resolution'/'contracts'/'robot_state'/'rules'/'common.yaml').read_text())


def test_both_new_schemas_registered_and_all_packaged_yaml_valid():
    registry = SchemaRegistry()
    for name in ('resolution_policy.schema.json', 'resolution_rules.schema.json'):
        assert registry.schemas[name]['$schema'].endswith('2020-12/schema')
    for file in sorted((ROOT/'resolution/policies').glob('*.yaml')):
        if file.name == 'catalog.yaml':
            continue
        assert not check_schema(yaml.safe_load(file.read_text()), 'resolution_policy.schema.json'), file
        assert load_policy(file).mode in ('STRICT', 'ASSISTED', 'FLEXIBLE')
    for module in ROBOT_STATE.rule_modules:
        file = ROOT/'resolution'/'contracts'/module.split('/')[0]/'rules'/f"{module.split('/')[1]}.yaml"
        assert not check_schema(yaml.safe_load(file.read_text()), 'resolution_rules.schema.json'), file
        assert load_rules(file).rules
    assert load_all_rules().rules
    assert ResolutionConsistencyChecker().check().valid


@pytest.mark.parametrize('edit', [
    lambda p: p.update(mode='INVENTED'),
    lambda p: p.update(allowed_methods=['VLM_GUESS']),
    lambda p: p.update(allowed_actions=['SET_FIELD']),
    lambda p: p.update(allowed_methods=['REGISTRY_LOOKUP', 'REGISTRY_LOOKUP']),
    lambda p: p.update(allowed_actions=['REQUEST_SOURCE', 'REQUEST_SOURCE']),
    lambda p: p.update(surprise=True),
    lambda p: p.update(version=2),
    lambda p: p.update(policy_id=''),
    lambda p: p.update(mode='STRICT',allowed_methods=['REGISTRY_LOOKUP']),
    lambda p: p.update(mode='STRICT',allowed_actions=['MARK_UNKNOWN'],allowed_methods=[]),
])
def test_policy_schema_and_loader_reject_unregistered_or_invalid_settings(tmp_path, edit):
    policy = good_policy()
    edit(policy)
    # Mode names are now checked against the packaged policy catalog in Python.
    # The JSON Schema only enforces the mode string's structural grammar.
    if policy['mode'] == 'INVENTED':
        assert not check_schema(policy, 'resolution_policy.schema.json')
    else:
        assert check_schema(policy, 'resolution_policy.schema.json')
    with pytest.raises(ConfigurationError):
        load_policy(write_yaml(tmp_path, 'invalid_policy.yaml', policy))


def test_custom_policy_subset_passes_without_new_method_implementations(tmp_path):
    obj = good_policy()
    obj.update(policy_id='assisted_registry_only', allowed_methods=['REGISTRY_LOOKUP'])
    assert not check_schema(obj, 'resolution_policy.schema.json')
    loaded = load_policy(write_yaml(tmp_path, 'allowed.yaml', obj))
    assert loaded.allowed_methods == frozenset({'REGISTRY_LOOKUP'})
    assert loaded.mode == 'ASSISTED'
    # ASSISTED cannot use a template even when the fallback is declared.
    candidate = json.loads((ROOT/'examples'/'robot_states'/'candidates'/
                           'robot_state.husky_missing_status_message.json').read_text())
    outcome = ResolutionEngine('ASSISTED', policy=loaded, document_type='robot_state').resolve(candidate, include_optional=True)
    assert outcome.snapshot_outcome == 'VALID_SNAPSHOT'
    assert any(a.action == 'FILE_LOOKUP' and a.outcome == 'NOT_PERMITTED'
               for a in outcome.actions)
    assert 'status_message' not in outcome.candidate
    assert any(a.action == 'TEMPLATE' and a.outcome == 'NOT_PERMITTED'
               for a in outcome.actions)


@pytest.mark.parametrize('edit', [
    lambda r: r.update(document_type='UNREGISTERED'),
    lambda r: r.update(schema_name='../external.schema.json'),
    lambda r: r.update(version=1),
    lambda r: r.update(extra_key=1),
    lambda r: r['rules'].update({'../../../etc/passwd': {'on_missing': [{'action':'REQUEST_SOURCE'}]}}),
    lambda r: r['rules'].update({'robot_id': {'when_present':'robot_id'}}),
    lambda r: r['rules']['robot_id'].update(on_missing=[]),
    lambda r: r['rules']['robot_id'].update(on_missing=[{'action':'MAKE_UP_VALUE'}]),
    lambda r: r['rules']['robot_id'].update(on_missing=[{'method':'LLM_GUESS','source':'FOO'}]),
    lambda r: r['rules']['robot_id'].update(on_missing=[{'method':'REGISTRY_LOOKUP'}]),
    lambda r: r['rules']['robot_id'].update(on_missing=[{'action':'MARK_UNKNOWN'}]),
    lambda r: r['rules']['robot_id'].update(on_missing=[{'action':'MARK_UNKNOWN','value':'KNOWN'}]),
    lambda r: r['rules']['robot_id'].update(on_missing=[{'action':'REQUEST_SOURCE','value':'UNKNOWN'}]),
    lambda r: r['rules']['robot_id'].update(on_missing=[{'action':'REQUEST_SOURCE','method':'CONSTANT','source':'FOO'}]),
    lambda r: r['rules']['robot_id'].update(when={'path':'faults.status','in':[]}),
    lambda r: r['rules']['robot_id'].update(when={'path':'faults.status','in':['KNOWN','KNOWN']}),
    lambda r: r['rules']['robot_id'].update(when={'path':'faults.status','in':[123]}),
])
def test_rules_schema_and_loader_reject_invalid_grammar(tmp_path, edit):
    obj = good_rules()
    edit(obj)
    assert check_schema(obj,'resolution_rules.schema.json')
    with pytest.raises(ConfigurationError):
        load_rules(write_yaml(tmp_path,'invalid_rules.yaml', obj))


def test_one_central_grammar_can_validate_future_contract_rule_but_cannot_activate_it(tmp_path):
    # Schema checks configuration *syntax*, not field applicability or installed providers.
    obj = {
        'version':2, 'document_type':'navigation_maps',
        'schema_name':'navigation_maps.schema.json',
        'rules':{'map_revision':{'on_missing':[
            {'method':'REGISTRY_LOOKUP','source':'ACTIVE_MAP_REVISION'},
            {'action':'REQUEST_SOURCE'}]}}
    }
    assert not check_schema(obj, 'resolution_rules.schema.json')
    with pytest.raises(ConfigurationError, match='Rules must target robot_state'):
        load_rules(write_yaml(tmp_path,'future_map_rules.yaml', obj))
    with pytest.raises(ConfigurationError, match='Unsupported rules document type'):
        load_all_rules('navigation_maps')


def test_structurally_valid_but_unapproved_source_and_field_blocked_in_python(tmp_path):
    obj = good_rules()
    obj['rules']['profile_revision']['on_missing'][0]['source'] = 'ACTIVE_MAP_REVISION'
    assert not check_schema(obj,'resolution_rules.schema.json')
    with pytest.raises(ConfigurationError, match='Source is not registered'):
        load_rules(write_yaml(tmp_path,'wrong_source.yaml',obj))

    obj = good_rules()
    obj['rules']['nonexistent_state_field'] = {'on_missing':[{'action':'REQUEST_SOURCE'}]}
    assert not check_schema(obj,'resolution_rules.schema.json')
    with pytest.raises(ConfigurationError, match='Unregistered rule fields'):
        load_rules(write_yaml(tmp_path,'wrong_field.yaml',obj))

    obj = good_rules()
    obj['rules']['profile_revision']['on_missing'] = [{'action':'MARK_UNKNOWN','value':'UNKNOWN'}]
    assert not check_schema(obj,'resolution_rules.schema.json')
    with pytest.raises(ConfigurationError, match='marked UNKNOWN'):
        load_rules(write_yaml(tmp_path,'unsafe_unknown.yaml',obj))


def test_required_controls_localization_pose_and_optional_velocity():
    doc = json.loads((ROOT/'examples'/'robot_states'/'robot_state.husky_fixed.json').read_text())
    resolver = ResolutionEngine('ASSISTED', document_type='robot_state')
    assert resolver.resolve(doc).snapshot_outcome == 'VALID_SNAPSHOT'
    no_velocity = deepcopy(doc)
    no_velocity['subsystems']['mobile_base'].pop('velocity')
    assert resolver.resolve(no_velocity).snapshot_outcome == 'VALID_SNAPSHOT'

    missing_control = deepcopy(doc)
    missing_control['subsystems']['mobile_base'].pop('control_state')
    result = resolver.resolve(missing_control)
    assert result.snapshot_outcome == 'REJECT_SNAPSHOT'
    assert any(a.action == 'REQUEST_SOURCE' and a.path.endswith('.control_state')
               for a in result.actions)

    for missing_field in ('pose', 'frame_id', 'observed_at'):
        missing = deepcopy(doc)
        missing['subsystems']['mobile_base']['localization'].pop(missing_field)
        assert resolver.resolve(missing).snapshot_outcome == 'REJECT_SNAPSHOT'

    with_map_identity = deepcopy(doc)
    with_map_identity['subsystems']['mobile_base']['localization']['map_ref'] = 'MAP_LAB'
    assert resolver.resolve(with_map_identity).snapshot_outcome == 'REJECT_SNAPSHOT'


def test_mark_unknown_on_present_is_rejected(tmp_path):
    # An already-authorized UNKNOWN target cannot downgrade an existing value.
    obj = yaml.safe_load((ROOT / 'resolution' / 'contracts' / 'robot_state' / 'rules' / 'faults.yaml').read_text())
    obj['rules']['faults.status']['on_present'] = [{'action': 'MARK_UNKNOWN', 'value': 'UNKNOWN'}]
    assert check_schema(obj, 'resolution_rules.schema.json')
    with pytest.raises(ConfigurationError, match='rules JSON Schema violation'):
        load_rules(write_yaml(tmp_path, 'invalid_present_unknown.yaml', obj))
