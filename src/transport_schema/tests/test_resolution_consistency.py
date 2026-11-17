"""Schema-derived configuration audit and safety regression tests."""
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import json
import shutil

import pytest

from backbone_contracts.errors import ConfigurationError
from backbone_contracts.resolution.config import (
    ResolutionPolicy, ResolutionRules, load_all_rules, load_policy, load_rules,
)
from backbone_contracts.resolution.consistency import (
    ResolutionConsistencyChecker,
)
from backbone_contracts.resolution.schema_index import SchemaPathIndex
from backbone_contracts.resolution.engine import ResolutionEngine
from backbone_contracts.schema_registry import SchemaRegistry
from backbone_contracts.validation.schema_validator import SchemaValidator
from backbone_contracts.validation.robot_state_validator import RobotStateValidator

ROOT = Path(__file__).resolve().parents[1]


def codes(report):
    return {issue.code for issue in report.errors}


def example(name):
    return json.loads((ROOT / 'examples' / 'robot_states' / name).read_text())


def mutate_schemas(mutator):
    schemas = SchemaRegistry()
    # Independent copy of all JSON Schema resources; no changes to package files.
    schemas.schemas = deepcopy(schemas.schemas)
    mutator(schemas.schemas)
    return schemas


def test_resolution_configuration_is_consistent():
    checker = ResolutionConsistencyChecker(
        schemas=SchemaRegistry(), rules=load_all_rules())
    report = checker.check()
    assert not report.errors
    assert 'schema_version' in report.reviewed_inputs
    assert 'subsystems.mobile_base.localization.pose' in report.reviewed_inputs


def test_custom_registry_reaches_final_validation(tmp_path):
    shutil.copytree(ROOT / 'schema', tmp_path / 'schema')
    path = tmp_path / 'schema' / 'robot_state' / 'robot_state.schema.json'
    schema = json.loads(path.read_text())
    schema['properties']['sequence']['minimum'] = 100
    path.write_text(json.dumps(schema))
    schemas = SchemaRegistry(tmp_path / 'schema')
    resolver = ResolutionEngine(document_type='robot_state', schemas=schemas)

    document = example('robot_state.husky_fixed.json')
    result = resolver.resolve(document)
    assert result.snapshot_outcome == 'REJECT_SNAPSHOT'
    assert any(f.code == 'SCHEMA.MINIMUM' and f.path == 'sequence' for f in result.report.findings)
    document['sequence'] = 100
    assert resolver.resolve(document).snapshot_outcome == 'VALID_SNAPSHOT'


def test_validator_rejects_conflicting_explicit_registries():
    with pytest.raises(ConfigurationError, match='registry must agree'):
        RobotStateValidator(SchemaValidator(), schemas=SchemaRegistry())


def test_unknown_resolution_path_is_rejected(tmp_path):
    original = deepcopy(load_all_rules().rules)
    original['subsystems.mobile_base.made_up'] = {'on_missing': [{'action': 'REQUEST_SOURCE'}]}
    result = ResolutionConsistencyChecker(rules=ResolutionRules(original)).check()
    assert 'RULE.PATH' in codes(result)
    # Configuration cannot bypass hardcoded authorization with an explicit YAML path.
    file = tmp_path/'bad_rules.yaml'
    file.write_text('version: 2\ndocument_type: robot_state\nschema_name: robot_state.schema.json\nrules:\n'
                    '  subsystems.mobile_base.made_up:\n    on_missing: [{action: REQUEST_SOURCE}]\n')
    with pytest.raises(ConfigurationError):
        load_rules(file)


def test_mark_unknown_requires_schema_support():
    original = deepcopy(load_all_rules().rules)
    original['power.status'] = {'on_missing': [
        {'action': 'MARK_UNKNOWN', 'value': 'UNKNOWN'}]}
    def remove_unknown(schemas):
        schema = schemas['power.schema.json']
        schema['properties']['status']['enum'].remove('UNKNOWN')
    result = ResolutionConsistencyChecker(
        schemas=mutate_schemas(remove_unknown), rules=ResolutionRules(original)).check()
    assert 'RULE.MARK_UNKNOWN' in codes(result)


def test_new_required_field_needs_review():
    def new_sensor(schemas):
        doc = schemas['robot_state.schema.json']
        doc['properties']['sensor_health'] = {'type': 'object'}
        doc['required'].append('sensor_health')
    result = ResolutionConsistencyChecker(schemas=mutate_schemas(new_sensor)).check()
    assert any(i.code == 'COVERAGE.REVIEW_REQUIRED' and i.path == 'sensor_health'
               for i in result.errors)
    # Optional new fields don't require fabricated resolution rules.
    def optional_sensor(schemas):
        schemas['robot_state.schema.json']['properties']['sensor_health'] = {'type': 'object'}
    assert ResolutionConsistencyChecker(schemas=mutate_schemas(optional_sensor)).check().valid


def test_new_conditional_required_field_needs_review():
    def conditional_sensor(schemas):
        power = schemas['power.schema.json']
        power['properties']['sources']['items']['properties']['sensor_health'] = {'type': 'object'}
        power['properties']['sources']['items']['required'].append('sensor_health')
    result = ResolutionConsistencyChecker(schemas=mutate_schemas(conditional_sensor)).check()
    assert any(i.code == 'COVERAGE.REVIEW_REQUIRED' and
               i.path == 'power.sources[].sensor_health' for i in result.errors)


def test_strict_never_autofills_missing_values(tmp_path):
    policy = load_policy('strict')
    assert policy.allowed_methods == frozenset()
    assert policy.allowed_actions == frozenset({'REQUEST_SOURCE'})
    modified = replace(policy, allowed_methods=frozenset({'REGISTRY_LOOKUP'}))
    assert 'POLICY.STRICT_AUTOFILL' in codes(
        ResolutionConsistencyChecker(policies=[modified, load_policy('assisted'), load_policy('flexible')]).check())
    # Even a syntactically well-formed edited STRICT policy cannot enable autofill.
    path = tmp_path / 'unsafe_strict.yaml'
    content = (ROOT/'resolution/policies/strict.yaml').read_text().replace(
        'allowed_methods: []', 'allowed_methods: [REGISTRY_LOOKUP]')
    path.write_text(content)
    with pytest.raises(ConfigurationError):
        load_policy(path)
    doc = example('robot_state.husky_fixed.json')
    del doc['profile_revision']
    doc.pop('status_message', None)
    out = ResolutionEngine('STRICT', document_type='robot_state').resolve(doc)
    assert out.snapshot_outcome == 'REJECT_SNAPSHOT'
    assert 'profile_revision' not in out.candidate
    assert 'status_message' not in out.candidate


def test_conditional_required_fields():
    validator = SchemaValidator()
    doc = example('robot_state.husky_fixed.json')
    loc = doc['subsystems']['mobile_base']['localization']
    assert validator.check(doc, 'robot_state.schema.json').valid
    loc.pop('pose')
    assert not validator.check(doc, 'robot_state.schema.json').valid  # OK requires a full pose.
    loc['status'] = 'LOST'
    assert validator.check(doc, 'robot_state.schema.json').valid  # LOST must not carry pose.
    loc['pose'] = {
        'position': {'x_m': 0, 'y_m': 0, 'z_m': 0},
        'orientation': {'x': 0, 'y': 0, 'z': 0, 'w': 1}}
    assert not validator.check(doc, 'robot_state.schema.json').valid
    resolved = ResolutionEngine('ASSISTED', document_type='robot_state').resolve(doc)
    assert 'pose' in resolved.candidate['subsystems']['mobile_base']['localization']
    assert not validator.check(resolved.candidate, 'robot_state.schema.json').valid
    assert any(a.action=='REQUEST_SOURCE' for a in resolved.actions)

    external = example('robot_state.fixed_arm.json')
    power = external['power']
    assert validator.check(external, 'robot_state.schema.json').valid
    del power['sources'][0]['observed_at']
    assert not validator.check(external, 'robot_state.schema.json').valid
    power['sources'][0]['observed_at'] = external['timestamp']
    power['sources'].append({'power_id':'backup_supply','supply_type':'BATTERY',
                             'status':'OK','observed_at':external['timestamp']})
    assert validator.check(external, 'robot_state.schema.json').valid
    power['observed_at'] = external['timestamp']
    assert not validator.check(external, 'robot_state.schema.json').valid  # Summary cannot impersonate source time


def test_missing_null_unknown_invalid_conflict_are_not_invented():
    doc = example('robot_state.husky_fixed.json')
    doc['power']['status'] = None
    out = ResolutionEngine('ASSISTED', document_type='robot_state').resolve(doc)
    assert out.snapshot_outcome == 'REJECT_SNAPSHOT'  # null is present but invalid
    assert out.candidate['power']['status'] is None
    doc['power']['status'] = 'UNKNOWN'
    assert SchemaValidator().check(doc, 'robot_state.schema.json').valid  # structurally valid, not proof of readiness
    doc['power']['status'] = 'PHYSICALLY_HEALTHY'
    assert not SchemaValidator().check(doc, 'robot_state.schema.json').valid
    doc['power']['status'] = 'OK'
    doc['profile_revision'] = 'config_different'
    # A wrong revision is not replaced by REGISTRY_LOOKUP on a present field.
    assert ResolutionEngine('ASSISTED', document_type='robot_state').resolve(doc).candidate['profile_revision'] == 'config_different'


def test_remove_field_must_be_conditionally_optional():
    def forbid_removal(schemas):
        localization = schemas['mobile_base.schema.json']['properties']['localization']
        localization['allOf'].append({
            'if': {'properties': {'status': {'const': 'LOST'}}, 'required': ['status']},
            'then': {'required': ['pose']},
        })
    result = ResolutionConsistencyChecker(schemas=mutate_schemas(forbid_removal)).check()
    assert 'RULE.REMOVE_REQUIRED' not in codes(result)
    assert 'subsystems.mobile_base.localization.pose' in load_all_rules().rules


def test_mismatched_source_is_rejected_by_checker():
    original = deepcopy(load_all_rules().rules)
    original['profile_revision']['on_missing'][0]['source'] = 'DEFAULT_STATUS_MESSAGE'
    result = ResolutionConsistencyChecker(rules=ResolutionRules(original)).check()
    assert 'RULE.SOURCE' in codes(result)


def test_required_field_review_cannot_be_stale_or_empty():
    r = ResolutionConsistencyChecker(reviewed_inputs={'schema_version': ''}).check()
    assert 'COVERAGE.REVIEW_REQUIRED' in codes(r)
    r = ResolutionConsistencyChecker(reviewed_inputs={
        **ResolutionConsistencyChecker().reviewed_inputs, 'subsystems.sensor_that_is_not_required': 'old review'
    }).check()
    assert 'COVERAGE.STALE_REVIEW' in codes(r)


def test_schema_path_index_resolves_nested_refs_and_array_items():
    idx = SchemaPathIndex(SchemaRegistry())
    assert idx.accepts('subsystems.manipulators.joint_state_status', 'KNOWN')
    assert not idx.accepts('subsystems.manipulators.joint_state_status', 'UNVERIFIED')
    assert idx.accepts('attachments.status', 'EMPTY')
    assert not idx.condition_values_are_valid('power.sources.supply_type', ['FUEL_CELL'])


def test_method_mismatch_cannot_pass_consistency_audit():
    rules = deepcopy(load_all_rules().rules)
    rules['profile_revision']['on_missing'][0]['method'] = 'FILE_LOOKUP'
    report = ResolutionConsistencyChecker(rules=ResolutionRules(rules)).check()
    assert 'RULE.SOURCE' in codes(report)


def test_nonexistent_source_method_is_rejected_by_policy():
    policy = replace(load_policy('assisted'), allowed_methods=frozenset({'REGISTRY_LOOKUP','ARBITRARY_GENERATOR'}))
    report = ResolutionConsistencyChecker(policies=[load_policy('strict'), policy, load_policy('flexible')]).check()
    assert 'POLICY.UNREGISTERED' in codes(report)


def test_fixed_enum_default_rejected_if_schema_removes_unknown():
    def remove_unknown(schemas):
        faults = schemas['robot_state.schema.json']['properties']['faults']
        faults['properties']['status']['enum'].remove('UNKNOWN')
    report = ResolutionConsistencyChecker(schemas=mutate_schemas(remove_unknown)).check()
    assert 'SOURCE.ENUM_VALUE' in codes(report)
