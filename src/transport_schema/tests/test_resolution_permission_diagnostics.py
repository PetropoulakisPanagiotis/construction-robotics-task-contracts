"""Derived rule permissions, producer reviews and hard safety diagnostics."""
from copy import deepcopy

import pytest

from backbone_contracts.errors import ConfigurationError
from backbone_contracts.resolution.config import ResolutionRules, load_all_rules, load_rules
from backbone_contracts.resolution.consistency import ResolutionConsistencyChecker
from backbone_contracts.resolution.contracts.robot_state import ROBOT_STATE
from backbone_contracts.schema_registry import SchemaRegistry


def warnings_for(report, code):
    return {issue.path for issue in report.warnings if issue.code == code}


def errors_for(report, code):
    return {issue.path for issue in report.errors if issue.code == code}


def test_no_redundant_unused_authorization_warnings():
    report = ResolutionConsistencyChecker().check()
    assert report.valid
    assert ROBOT_STATE.allowed_paths == frozenset(load_all_rules().rules)
    assert not warnings_for(report, 'RULE.UNUSED_ALLOWED_PATH')
    assert not warnings_for(report, 'RULE.UNUSED_UNKNOWN_PATH')
    assert not warnings_for(report, 'COVERAGE.PRODUCER_AUTO_RESOLUTION')


def test_caller_rule_cannot_add_target_even_if_schema_has_it(tmp_path):
    field = 'subsystems.mobile_base.velocity.status'  # existing, schema-backed enum
    assert field not in ROBOT_STATE.allowed_paths
    file = tmp_path / 'extra_target.yaml'
    file.write_text('version: 2\ndocument_type: robot_state\n'
                    'schema_name: robot_state.schema.json\nrules:\n'
                    f'  {field}:\n    on_missing:\n'
                    '      - {action: REQUEST_SOURCE}\n')
    with pytest.raises(ConfigurationError, match='Unregistered rule fields'):
        load_rules(file)

    rules = deepcopy(load_all_rules().rules)
    rules[field] = {'on_missing': [{'action': 'REQUEST_SOURCE'}]}
    report = ResolutionConsistencyChecker(rules=ResolutionRules(rules)).check()
    assert field in errors_for(report, 'RULE.UNREGISTERED_PATH')


def test_schema_supporting_unknown_is_not_enough_to_authorize_mark_unknown(tmp_path):
    field = 'subsystems.mobile_base.velocity.status'
    assert SchemaRegistry().schemas  # Verified schema index below
    from backbone_contracts.resolution.schema_index import SchemaPathIndex
    assert SchemaPathIndex(SchemaRegistry()).accepts(field, 'UNKNOWN')
    file = tmp_path / 'auto_unknown.yaml'
    file.write_text('version: 2\ndocument_type: robot_state\n'
                    'schema_name: robot_state.schema.json\nrules:\n'
                    f'  {field}:\n    on_missing:\n'
                    '      - {action: MARK_UNKNOWN, value: UNKNOWN}\n')
    with pytest.raises(ConfigurationError, match='Unregistered rule fields'):
        load_rules(file)
    # An injected rule on an already-authorized target still cannot grant a
    # MARK_UNKNOWN action unless the packaged modules approved it.
    field = 'robot_id'
    file.write_text('version: 2\ndocument_type: robot_state\n'
                    'schema_name: robot_state.schema.json\nrules:\n'
                    f'  {field}:\n    on_missing:\n'
                    '      - {action: MARK_UNKNOWN, value: UNKNOWN}\n')
    with pytest.raises(ConfigurationError, match='marked UNKNOWN'):
        load_rules(file)


def test_unknown_rule_schema_drift_is_hard_error():
    schemas = SchemaRegistry()
    schemas.schemas = deepcopy(schemas.schemas)
    schemas.schemas['power.schema.json']['properties']['status']['enum'].remove('UNKNOWN')
    report = ResolutionConsistencyChecker(schemas=schemas).check()
    assert 'power.status' in errors_for(report, 'RULE.UNKNOWN_STATUS_SCHEMA')
    assert not report.valid


def test_reviewed_producer_input_with_auto_value_supplier_warns():
    rules = deepcopy(load_all_rules().rules)
    field = 'subsystems.mobile_base.localization.pose'
    rules[field]['on_missing'] = [{'method': 'CONSTANT', 'source': 'DEFAULT_STATUS_MESSAGE'}]
    report = ResolutionConsistencyChecker(rules=ResolutionRules(rules)).check()
    assert field in warnings_for(report, 'COVERAGE.PRODUCER_AUTO_RESOLUTION')
    assert field in errors_for(report, 'RULE.SOURCE')
    assert not report.valid


def test_producer_owned_request_source_and_conditional_removal_do_not_warn():
    report = ResolutionConsistencyChecker().check()
    assert report.valid
    assert 'power.sources' in report.reviewed_inputs or 'power.sources' in load_all_rules().rules
    assert not warnings_for(report, 'COVERAGE.PRODUCER_AUTO_RESOLUTION')


def test_missing_required_coverage_and_stale_review_remain_hard_errors():
    incomplete = ResolutionConsistencyChecker(reviewed_inputs={'schema_version': 'producer'}).check()
    assert errors_for(incomplete, 'COVERAGE.REVIEW_REQUIRED')
    stale = ResolutionConsistencyChecker(reviewed_inputs={
        **ResolutionConsistencyChecker().reviewed_inputs, 'old.field': 'no longer required',
    }).check()
    assert 'old.field' in errors_for(stale, 'COVERAGE.STALE_REVIEW')


def test_direct_injected_rule_cannot_mark_present_value_unknown():
    # Direct ResolutionRules injection does not go through YAML schema parsing.
    rules = deepcopy(load_all_rules().rules)
    rules['faults.status']['on_present'] = [{'action': 'MARK_UNKNOWN', 'value': 'UNKNOWN'}]
    report = ResolutionConsistencyChecker(rules=ResolutionRules(rules)).check()
    assert 'faults.status' in errors_for(report, 'RULE.MARK_UNKNOWN_ON_PRESENT')
    assert not report.valid
