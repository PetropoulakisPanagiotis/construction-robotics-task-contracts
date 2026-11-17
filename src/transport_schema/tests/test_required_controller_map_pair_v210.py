"""Schema v2.10: explicit controller reporting, unchanged map-status distinctions."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import json

import pytest

from backbone_contracts import RobotStateValidator, SchemaRegistry, RobotStateProfileContext, StateContext
from backbone_contracts.resolution import ResolutionEngine

HERE = Path(__file__).resolve().parents[1]


def fixture(filename: str) -> dict:
    return json.loads((HERE / 'examples' / 'robot_states' / filename).read_text())


def validate(doc: dict):
    return RobotStateValidator().check(doc)


@pytest.mark.parametrize('subsystem,filename', [
    ('mobile_base', 'robot_state.husky_fixed.json'),
    ('manipulators', 'robot_state.fixed_arm.json'),
    ('grippers', 'robot_state.fixed_arm.json'),
])
def test_each_present_subsystem_requires_control_state(subsystem, filename):
    state = fixture(filename)
    entry = state['subsystems'][subsystem]
    if isinstance(entry, list):
        entry = entry[0]
    assert validate(state).valid
    del entry['control_state']
    result = validate(state)
    assert not result.valid
    assert any('control_state' in item.message for item in result.findings)


@pytest.mark.parametrize('subsystem,filename', [
    ('mobile_base', 'robot_state.husky_fixed.json'),
    ('manipulators', 'robot_state.fixed_arm.json'),
    ('grippers', 'robot_state.fixed_arm.json'),
])
@pytest.mark.parametrize('status', ['ENABLED', 'DISABLED', 'FAULT', 'UNKNOWN'])
def test_control_states_valid_independent_of_root_status(subsystem,filename,status):
    state = fixture(filename)
    entry = state['subsystems'][subsystem]
    if isinstance(entry,list):
        entry = entry[0]
    state['operational_state'] = 'READY'
    entry['control_state'] = status
    assert validate(state).valid


@pytest.mark.parametrize('bad',[None, '', 'READY', 1, 'INACTIVE'])
def test_controller_invalid_values_rejected(bad):
    state = fixture('robot_state.husky_fixed.json')
    state['subsystems']['mobile_base']['control_state'] = bad
    assert not validate(state).valid


def test_missing_base_control_requires_source_never_infers_enabled():
    state=fixture('robot_state.husky_fixed.json')
    state['subsystems']['mobile_base'].pop('control_state')
    res=ResolutionEngine('ASSISTED', document_type='robot_state').resolve(state)
    assert res.snapshot_outcome=='REJECT_SNAPSHOT'
    assert any(x.path=='subsystems.mobile_base.control_state' and x.action=='REQUEST_SOURCE' for x in res.actions)
    assert 'control_state' not in res.candidate['subsystems']['mobile_base']


@pytest.mark.parametrize('status', ['LOST', 'UNKNOWN'])
def test_unlocalized_state_must_not_contain_map_or_pose(status):
    state=fixture('robot_state.husky_localization_lost.json')
    loc=state['subsystems']['mobile_base']['localization']
    loc['status']=status
    assert validate(state).valid
    loc['map_ref']='MAP_LAB'
    assert not validate(state).valid
    loc.pop('map_ref')
    loc['pose']=fixture('robot_state.husky_fixed.json')['subsystems']['mobile_base']['localization']['pose']
    assert not validate(state).valid


@pytest.mark.parametrize('status', ['OK', 'DEGRADED'])
def test_localized_requires_pose_frame_and_timestamp(status):
    for missing in ('pose','frame_id','observed_at'):
        state=fixture('robot_state.husky_fixed.json')
        loc=state['subsystems']['mobile_base']['localization']
        loc['status']=status
        loc.pop(missing)
        assert not validate(state).valid


def test_global_status_enum_and_optional_velocity_unchanged():
    schema=SchemaRegistry().schemas['robot_state.schema.json']
    assert schema['properties']['schema_version']['const']=='2.12'
    assert schema['properties']['operational_state']['enum']==['STANDBY','READY','EXECUTING','PAUSED','FAULT','ESTOP','UNKNOWN']
    for kind in ('mobile_base','manipulator','gripper'):
        spec=SchemaRegistry().schemas[f'{kind}.schema.json']
        assert 'control_state' in spec['required']
    state=fixture('robot_state.husky_fixed.json')
    state['subsystems']['mobile_base'].pop('velocity')
    result=validate(state)
    assert result.valid
    assert any(x.code=='STATE.STOPPED_UNVERIFIED' for x in result.findings)


def test_lost_example_valid_against_profile_without_fabricating_map():
    profile=RobotStateProfileContext.load(HERE/'examples/robot_states/profile_contexts/husky_fixed.profile_context.json')
    state=fixture('robot_state.husky_localization_lost.json')
    res=RobotStateValidator().check(state, context=StateContext(profile=profile))
    assert res.valid
    assert state['subsystems']['mobile_base']['control_state']=='UNKNOWN'
