"""KNOWN records measurements, not metadata or assumed zeros."""
from __future__ import annotations
from copy import deepcopy
import json
from pathlib import Path
import pytest
from backbone_contracts import RobotState, RobotStateValidator
from backbone_contracts.errors import ContractValidationError

EXAMPLE = Path(__file__).resolve().parents[1] / 'examples/robot_states/robot_state.fixed_arm.json'


def state():
    return json.loads(EXAMPLE.read_text())


def observed_joint(doc):
    return doc['subsystems']['manipulators'][0]['joints'][0]


def test_known_requires_timestamp_and_real_joint_measurements():
    candidate = state()
    candidate['subsystems']['manipulators'][0].pop('observed_at')
    assert not RobotStateValidator().check(candidate).valid
    candidate = state()
    joint = observed_joint(candidate)
    for key in ('position', 'position_unit', 'velocity', 'velocity_unit'):
        joint.pop(key)
    assert not RobotStateValidator().check(candidate).valid
    with pytest.raises(ContractValidationError):
        RobotState.from_dict(candidate)


def test_partial_joint_samples_are_reportable_but_not_proof_of_completeness():
    candidate = state()
    joint = observed_joint(candidate)
    joint.pop('velocity')
    joint.pop('velocity_unit')
    assert RobotStateValidator().check(candidate).valid
    assert 'velocity' not in joint
    candidate = state()
    joint = observed_joint(candidate)
    joint.pop('position')
    joint.pop('position_unit')
    assert RobotStateValidator().check(candidate).valid
    # Velocity-only is a partial report, not proof that all joint poses are known.
    assert 'position' not in joint


def test_unknown_cannot_include_claimed_joint_samples():
    candidate = state()
    candidate['subsystems']['manipulators'][0]['joint_state_status'] = 'UNKNOWN'
    assert not RobotStateValidator().check(candidate).valid
    candidate['subsystems']['manipulators'][0].pop('joints')
    assert RobotStateValidator().check(candidate).valid


def test_known_rejects_metadata_only_second_joint():
    candidate = state()
    candidate['subsystems']['manipulators'][0]['joints'].append({
        'joint_name': 'joint_2', 'joint_type': 'REVOLUTE'
    })
    assert not RobotStateValidator().check(candidate).valid


def test_old_schema_revision_not_silently_accepted():
    candidate = state()
    candidate['schema_version'] = '2.3'
    assert not RobotStateValidator().check(candidate).valid


def test_required_joint_position_coverage_uses_registered_configuration():
    from backbone_contracts.validation.robot_state_validator import StateContext, RobotStateProfileContext
    root = EXAMPLE.resolve().parents[2]
    profile = RobotStateProfileContext.load(root / 'examples/robot_states/profile_contexts/fixed_arm.profile_context.json')
    require = StateContext(profile=profile, require_complete_joint_positions=True)
    doc = state()
    assert RobotStateValidator().check(doc, context=require).valid
    doc['subsystems']['manipulators'][0]['joints'][0].pop('position')
    doc['subsystems']['manipulators'][0]['joints'][0].pop('position_unit')
    report = RobotStateValidator().check(doc, context=require)
    assert not report.valid
    assert any(x.code == 'STATE.JOINT_POSITION_COVERAGE' for x in report.findings)


def test_joint_coverage_abstains_without_declared_joint_names():
    from backbone_contracts.validation.robot_state_validator import StateContext, RobotStateProfileContext
    root = EXAMPLE.resolve().parents[2]
    from copy import deepcopy
    profile_doc = json.loads((root / 'examples/robot_states/profile_contexts/fixed_arm.profile_context.json').read_text())
    profile_doc.pop('manipulator_joints')
    ctx = StateContext(profile=RobotStateProfileContext.from_dict(profile_doc),
                       require_complete_joint_positions=True)
    report = RobotStateValidator().check(state(), context=ctx)
    assert not report.valid
    assert any(x.code == 'STATE.JOINT_CONFIGURATION_UNAVAILABLE' and x.blocking
               for x in report.findings)
