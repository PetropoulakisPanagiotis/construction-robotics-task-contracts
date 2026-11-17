"""Stable wire vocabulary, typed settings, and explicit mathematical bindings."""
from dataclasses import replace
from datetime import datetime, timezone
from enum import Enum
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from backbone_contracts import RobotStateValidator, StateContext, SchemaRegistry
from backbone_contracts.creation import IdentityService
from backbone_contracts.errors import ConfigurationError
from backbone_contracts.resolution import ResolutionEngine, PolicySelection
from backbone_contracts.resolution.consistency_codes import ConsistencyCode
from backbone_contracts.resolution.providers import DEFINITIONS
from backbone_contracts.resolution.actions import ACTION_HANDLERS
from backbone_contracts.storage.profile_repository import ProfileRepository
from backbone_contracts.timestamps import parse_timestamp
from backbone_contracts.types.enums import (Severity, EntityKind, SourceMethod,
                                           ResolutionAction, SnapshotOutcome, ResolutionMode)
from backbone_contracts.types.robot_state import (MotionState, LocalizationStatus,
                                                ObservationStatus, OperationalState,
                                                AttachmentStatus, PowerStatus,
                                                FaultSeverity, JointVelocityUnit)
from backbone_contracts.validation.checks import CheckBinding, CheckRegistry, CheckRunner
from backbone_contracts.validation.checks.registry import CheckDefinition
from backbone_contracts.validation.checks.registry_types import CheckOutcome
from backbone_contracts.validation.config import load_robot_state_validation_settings
from backbone_contracts.validation.result import ValidationReport
from backbone_contracts.validation.robot_state_validator import RobotStateProfileContext

ROOT = Path(__file__).resolve().parents[1]


def example(name='husky_fixed'):
    return json.loads((ROOT / 'examples' / 'robot_states' / f'robot_state.{name}.json').read_text())


def test_schema_vocabularies_and_python_names_agree():
    schemas = SchemaRegistry().schemas
    entries = (
        (MotionState, 'mobile_base.schema.json', ('properties', 'motion_state')),
        (LocalizationStatus, 'mobile_base.schema.json', ('properties', 'localization', 'properties', 'status')),
        (ObservationStatus, 'robot_state.schema.json', ('properties', 'faults', 'properties', 'status')),
        (OperationalState, 'robot_state.schema.json', ('properties', 'operational_state')),
        (AttachmentStatus, 'attachment.schema.json', ('properties', 'status')),
        (PowerStatus, 'power.schema.json', ('properties', 'status')),
        (FaultSeverity, 'robot_state.schema.json', ('properties', 'faults', 'properties', 'active', 'items', 'properties', 'severity')),
        (JointVelocityUnit, 'manipulator.schema.json', ('properties', 'joints', 'items', 'properties', 'velocity_unit')),
    )
    for enum, schema, path in entries:
        node = schemas[schema]
        for part in path:
            node = node[part]
        assert {member.value for member in enum} == set(node['enum'])
    assert {member.value for member in SourceMethod} == set(DEFINITIONS)
    assert {member.value for member in ResolutionAction} == set(ACTION_HANDLERS)


def test_all_existing_consistency_codes_keep_their_wire_values():
    expected = {
        'COVERAGE.PRODUCER_AUTO_RESOLUTION', 'COVERAGE.REVIEW_REQUIRED', 'COVERAGE.STALE_REVIEW',
        'POLICY.DUPLICATE_MODE', 'POLICY.MISSING_MODE', 'POLICY.STRICT_AUTOFILL', 'POLICY.UNREGISTERED',
        'POLICY_SELECTION.CONTRACT', 'POLICY_SELECTION.INVALID', 'POLICY_SELECTION.NO_RULE',
        'RULE.ALLOWED_PATH_ABSENT', 'RULE.INVALID_CONDITION', 'RULE.INVALID_STEP', 'RULE.MARK_UNKNOWN',
        'RULE.MARK_UNKNOWN_ON_PRESENT', 'RULE.PATH', 'RULE.REMOVE_REQUIRED', 'RULE.SOURCE',
        'RULE.UNKNOWN_ACTION', 'RULE.UNKNOWN_METHOD', 'RULE.UNKNOWN_STATUS_NOT_ALLOWED',
        'RULE.UNKNOWN_STATUS_PATH', 'RULE.UNKNOWN_STATUS_SCHEMA', 'RULE.UNREGISTERED_PATH',
        'SOURCE.CONSTANT_VALUE', 'SOURCE.DESCRIPTIVE_ONLY', 'SOURCE.ENUM_VALUE', 'SOURCE.INVALID_PATH',
        'SOURCE.TEMPLATE_VALUE', 'SOURCE.UNKNOWN_METHOD',
    }
    assert {member.value for member in ConsistencyCode} == expected


def test_enum_inputs_keep_plain_string_reports_and_identity_records(tmp_path):
    report = ValidationReport()
    report.add('semantic', Severity.UNKNOWN, 'EXAMPLE.UNAVAILABLE', 'No evidence')
    assert type(report.to_dict()['findings'][0]['severity']) is str
    assert report.valid and report.decision == 'REVIEW_REQUIRED'
    with pytest.raises(ValueError):
        report.add('semantic', 'INVALID_SEVERITY', 'EXAMPLE', 'Invalid')

    task_id = IdentityService(tmp_path).allocate_new(EntityKind.TASK)
    saved = json.loads((tmp_path / 'registry' / 'allocated_ids' / 'task' / f'{task_id}.json').read_text())
    assert saved == {'kind': 'task', 'id': task_id}

    result = ResolutionEngine(document_type='robot_state').resolve(example()).to_dict()
    assert result['snapshot_outcome'] == SnapshotOutcome.VALID_SNAPSHOT.value
    def plain(value):
        assert not isinstance(value, Enum)
        if isinstance(value, dict):
            for child in value.values(): plain(child)
        elif isinstance(value, list):
            for child in value: plain(child)
    plain(result)
    assert json.loads(json.dumps(result)) == result

    selection = PolicySelection(ResolutionMode.ASSISTED,
                                {'status_message': ResolutionMode.STRICT}, document_type='robot_state')
    result = ResolutionEngine(policy_selection=selection, document_type='robot_state').resolve(example()).to_dict()
    plain(result)


def test_timestamp_helper_preserves_aware_parsing_and_utc_normalization():
    assert parse_timestamp('2026-10-28T13:30:00+02:00') == datetime(2026, 10, 28, 11, 30, tzinfo=timezone.utc)
    assert parse_timestamp('2026-10-28T11:30:00Z').tzinfo is timezone.utc
    for invalid in ('2026-10-28T11:30:00', 'bad', 42):
        with pytest.raises(ValueError): parse_timestamp(invalid)


@pytest.mark.parametrize('joint_type,position_unit,velocity_unit,expected', [
    ('REVOLUTE', 'RAD', 'RAD_PER_S', False),
    ('PRISMATIC', 'M', 'M_PER_S', True),
])
def test_joint_threshold_uses_declared_units(joint_type, position_unit, velocity_unit, expected):
    document = example('fixed_arm')
    joint = document['subsystems']['manipulators'][0]['joints'][0]
    joint.update(joint_type=joint_type, position_unit=position_unit, velocity_unit=velocity_unit, velocity=0.04)
    context = StateContext(stopped_joint_linear_tolerance_mps=0.03,
                           stopped_joint_angular_tolerance_radps=0.05)
    report = RobotStateValidator().check(document, context=context)
    assert ('STATE.STOPPED_JOINT_MOVING' in {f.code for f in report.findings}) is expected


@pytest.mark.parametrize('velocity,moving', [(0.05, False), (-0.05, False), (0.05001, True)])
def test_default_joint_boundary_is_preserved(velocity, moving):
    document = example('fixed_arm')
    document['subsystems']['manipulators'][0]['joints'][0]['velocity'] = velocity
    report = RobotStateValidator().check(document)
    assert ('STATE.STOPPED_JOINT_MOVING' in {f.code for f in report.findings}) is moving


@pytest.mark.parametrize('value', [-1, True, float('inf'), float('nan')])
def test_new_tolerances_reject_invalid_settings_and_context(value):
    settings = load_robot_state_validation_settings()
    for name in ('stopped_joint_linear_tolerance_mps', 'stopped_joint_angular_tolerance_radps'):
        with pytest.raises(ConfigurationError): replace(settings, **{name: value})
        with pytest.raises(ValueError): StateContext(**{name: value})


def test_custom_defaults_survive_profile_context_resolution(tmp_path):
    config = yaml.safe_load((ROOT / 'validation_config' / 'checks' / 'robot_state.yaml').read_text())
    config['motion_checks']['stopped_linear_tolerance_mps'] = 0.005
    config_file = tmp_path / 'validation.yaml'
    config_file.write_text(yaml.safe_dump(config))
    validator = RobotStateValidator(validation_config_path=config_file)
    profile = RobotStateProfileContext.load(ROOT / 'examples' / 'robot_states' / 'profile_contexts' / 'husky_fixed.profile_context.json')
    ProfileRepository(tmp_path).register_revision(profile)
    document = example()
    base = document['subsystems']['mobile_base']
    base['motion_state'] = 'STOPPED'
    base['velocity'].update(status='KNOWN', linear_x_mps=0.02, angular_z_radps=0)
    resolver = ResolutionEngine(document_type='robot_state', validator=validator)
    result = resolver.resolve(document, registry_root=tmp_path)
    assert 'STATE.STOPPED_VELOCITY_MISMATCH' in {f.code for f in result.report.findings}

    explicit = validator.make_context(stopped_linear_tolerance_mps=0.03)
    result = resolver.resolve(document, context=explicit, registry_root=tmp_path)
    assert 'STATE.STOPPED_VELOCITY_MISMATCH' not in {f.code for f in result.report.findings}


def test_check_runner_uses_explicit_argument_mapping_and_caller_schedule():
    calls = []
    def within_limit(value, *, limit):
        calls.append((value, limit))
        return CheckOutcome('PASS' if value <= limit else 'FAIL', 'Above limit')
    definition = CheckDefinition('EXAMPLE_LIMIT', 'Test extension', within_limit,
                                 'EXAMPLE.LIMIT', 'EXAMPLE.MISSING', {'limit': 'custom_threshold'})
    registry = CheckRegistry({'EXAMPLE_LIMIT': definition})
    binding = CheckBinding('example_limit', 'EXAMPLE_LIMIT', 'reading', 'state', ('KNOWN',), {})
    runner = CheckRunner((binding,), registry=registry)
    report = ValidationReport()
    document = {'state': 'KNOWN', 'reading': 3}
    runner.run_extensions(document, context=SimpleNamespace(custom_threshold=2), report=report)
    assert calls == [(3, 2)]
    assert [f.code for f in report.findings] == ['EXAMPLE.LIMIT']
    runner.run_extensions(document, context=None, report=report, excluded_bindings=frozenset({'example_limit'}))
    assert calls == [(3, 2)]
    with pytest.raises(ConfigurationError, match='Missing check context attribute'):
        runner.run_one('example_limit', document, context=SimpleNamespace(), report=report)
