"""Robot State v2.9 contract changes: map revisions, optional base velocity and control state."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import json
import pytest

from backbone_contracts import ContractValidationError, RobotState, RobotStateValidator, StateContext, SchemaRegistry
from backbone_contracts.resolution import ResolutionEngine

EX = Path(__file__).resolve().parents[1] / 'examples' / 'robot_states'


def example(name='robot_state.husky_fixed.json'):
    return json.loads((EX/name).read_text())


def check(doc, **ctx):
    return RobotStateValidator().check(doc, context=StateContext(**ctx))


def codes(doc, **ctx):
    return {finding.code for finding in check(doc, **ctx).findings}


def test_version_is_bumped_and_central_operational_state_unchanged():
    schema=SchemaRegistry().schemas['robot_state.schema.json']
    assert schema['properties']['schema_version']['const']=='2.12'
    assert schema['properties']['operational_state']['enum']==['STANDBY','READY','EXECUTING','PAUSED','FAULT','ESTOP','UNKNOWN']
    previous=example()
    previous['schema_version']='2.9'
    assert not check(previous).valid


def test_velocity_is_optional_without_inventing_zero_or_proving_stopped():
    doc=example()
    del doc['subsystems']['mobile_base']['velocity']
    report=check(doc)
    assert report.valid, report
    assert 'STATE.STOPPED_UNVERIFIED' in {item.code for item in report.findings}
    assert 'velocity' not in doc['subsystems']['mobile_base']
    assert 'velocity' not in ResolutionEngine('ASSISTED', document_type='robot_state').resolve(doc).candidate['subsystems']['mobile_base']
    assert not any(act.path=='subsystems.mobile_base.velocity' for act in ResolutionEngine('ASSISTED', document_type='robot_state').resolve(doc).actions)


def test_optional_velocity_independent_of_localization_observation_freshness():
    doc=example('robot_state.husky_without_velocity.json')
    assert check(doc).valid
    assert 'STATE.STOPPED_UNVERIFIED' in codes(doc)


def test_reported_known_velocity_still_requires_timestamp():
    doc=example()
    doc['subsystems']['mobile_base']['velocity'].pop('observed_at')
    assert not check(doc).valid


@pytest.mark.parametrize('field', ['pose', 'frame_id', 'observed_at'])
def test_good_localization_requires_pose_and_frame_but_not_map_identity(field):
    doc=example()
    doc['subsystems']['mobile_base']['localization'].pop(field)
    assert not check(doc).valid


@pytest.mark.parametrize('status', ['OK', 'DEGRADED', 'UNKNOWN', 'LOST'])
def test_map_identity_is_rejected_in_robot_state(status):
    doc=example()
    loc=doc['subsystems']['mobile_base']['localization']
    if status in ('UNKNOWN', 'LOST'):
        doc['subsystems']['mobile_base']['localization']={'status':status}
        loc=doc['subsystems']['mobile_base']['localization']
    else:
        loc['status']=status
    assert check(doc).valid
    loc['map_ref']='MAP_LAB'
    assert not check(doc).valid
    del loc['map_ref']
    loc['map_revision']='r3'
    assert not check(doc).valid


def test_state_model_does_not_synthesize_map_reference():
    robot=RobotState.from_dict(example())
    assert 'map_ref' not in robot.mobile_base['localization']
    assert 'map_revision' not in robot.mobile_base['localization']
    with pytest.raises(ContractValidationError):
        robot.set_value('subsystems.mobile_base.localization.map_ref', 'MAP_LAB')


@pytest.mark.parametrize('kind,fixture',[
    ('mobile_base','robot_state.husky_fixed.json'),
    ('manipulators','robot_state.fixed_arm.json'),
    ('grippers','robot_state.tool_gripper.json'),
])
def test_control_state_allowed_and_validated_separately(kind, fixture):
    doc=example(fixture)
    item=(doc['subsystems'][kind] if kind=='mobile_base' else doc['subsystems'][kind][0])
    for state in ('ENABLED','DISABLED','FAULT','UNKNOWN'):
        item['control_state']=state
        assert check(doc).valid, (kind,state)
    item['control_state']='READY'
    assert not check(doc).valid
    item.pop('control_state')
    assert not check(doc).valid


def test_global_ready_and_disabled_local_controller_not_task_ready():
    doc=example()
    doc['operational_state']='READY'
    doc['subsystems']['mobile_base']['control_state']='DISABLED'
    assert check(doc).valid  # Schema and profile consistency, not mission admission.
    assert doc['subsystems']['mobile_base']['motion_state']=='STOPPED'


def test_no_map_registry_or_urdf_is_synthesized():
    doc=example()
    assert check(doc).valid
    assert set(doc['subsystems']['mobile_base']['localization'])>= {'pose','observed_at','frame_id'}
    assert 'map_asset' not in doc['subsystems']['mobile_base']['localization']
