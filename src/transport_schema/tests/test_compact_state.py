"""Breaking v2.4 contract: renamed joint status and compact single-source power."""
from copy import deepcopy
from pathlib import Path
import json
import pytest

from backbone_contracts import RobotStateValidator, RobotStateProfileContext, StateContext
from backbone_contracts.resolution import ResolutionEngine

EX = Path(__file__).resolve().parents[1] / 'examples' / 'robot_states'
def read(name): return json.loads((EX / name).read_text())

def check(doc): return RobotStateValidator().check(doc)

def context(name): return StateContext(profile=RobotStateProfileContext.load(EX / 'profile_contexts' / (name + '.profile_context.json')))

def test_fixed_manipulator_renamed_field():
    doc=read('robot_state.fixed_arm.json')
    assert doc['subsystems']['manipulators'][0]['joint_state_status']=='KNOWN'
    assert check(doc).valid
    assert RobotStateValidator().check(doc,context=context('fixed_arm')).valid

def test_old_joint_field_rejected_no_compatibility():
    doc=read('robot_state.fixed_arm.json')
    m=doc['subsystems']['manipulators'][0]
    m['joint_data_status']=m.pop('joint_state_status')
    assert not check(doc).valid

@pytest.mark.parametrize('file', ['robot_state.tool_gripper.json','robot_state.tool_camera.json','robot_state.tool_empty.json','robot_state.tool_unknown.json'])
def test_dynamic_tool_configs_still_valid(file):
    assert RobotStateValidator().check(read(file),context=context('tool_changer')).valid

def test_top_level_external_supply():
    doc=read('robot_state.fixed_arm.json')
    assert doc['power']=={'status':'OK','sources':[{
        'power_id':'arm_supply','supply_type':'EXTERNAL','status':'OK',
        'observed_at':doc['timestamp']}]}
    assert check(doc).valid


def test_legacy_nested_external_rejected():
    doc=read('robot_state.fixed_arm.json')
    doc['subsystems']['power']={'supply_type':'EXTERNAL','status':'OK','observed_at':doc['timestamp']}
    assert not check(doc).valid


def test_flat_battery_source():
    doc=read('robot_state.husky_fixed.json')
    assert doc['power']['sources'][0]['charge_percent']==90.0
    assert 'battery' not in doc['power']
    assert check(doc).valid


def test_old_nested_battery_rejected():
    doc=read('robot_state.husky_fixed.json')
    doc['power']['battery']={'status':'OK','charge_percent':90.0}
    assert not check(doc).valid


def test_charge_only_permitted_for_battery_source():
    doc=read('robot_state.fixed_arm.json')
    doc['power']['sources'][0]['charge_percent']=90.0
    assert not check(doc).valid


def test_missing_external_observation_time_blocked_not_filled():
    doc=read('robot_state.fixed_arm.json')
    del doc['power']['sources'][0]['observed_at']
    result=ResolutionEngine('ASSISTED', document_type='robot_state').resolve(doc)
    assert result.snapshot_outcome=='REJECT_SNAPSHOT'
    assert 'observed_at' not in result.candidate['power']['sources'][0]


def test_no_sensor_measurements_in_state():
    doc=read('robot_state.tool_camera.json')
    assert 'sensors' not in doc['subsystems']
    assert 'grippers' not in doc['subsystems']
    assert doc['attachments'][0]['attachment_id']=='inspection_camera_01'
    assert check(doc).valid


def test_multiple_power_sources_and_no_hybrid_enum():
    doc=read('robot_state.husky_fixed.json')
    doc['power']={'status':'DEGRADED','sources':[
      {'power_id':'base_battery','supply_type':'BATTERY','status':'OK',
       'charge_percent':80,'observed_at':doc['timestamp']},
      {'power_id':'arm_battery','supply_type':'BATTERY','status':'CRITICAL',
       'charge_percent':7,'observed_at':doc['timestamp']}]}
    assert check(doc).valid
    doc['power']['sources'][1]['supply_type']='HYBRID'
    assert not check(doc).valid

