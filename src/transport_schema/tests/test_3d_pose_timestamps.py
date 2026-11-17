"""v2.5 contract shape: source-time semantics, 3D localization and hybrid power."""
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import json
import math
import pytest

from backbone_contracts import RobotState, RobotStateValidator, StateContext, ContractValidationError
from backbone_contracts.resolution import ResolutionEngine

EX = Path(__file__).resolve().parents[1] / 'examples' / 'robot_states'


def husky():
    return json.loads((EX / 'robot_state.husky_fixed.json').read_text())


def validate(doc, **kwargs):
    return RobotStateValidator().check(doc, context=StateContext(**kwargs))


def codes(doc, **kwargs):
    return {f.code for f in validate(doc, **kwargs).findings}


def test_3d_pose_is_structurally_required_and_quaternion_normalized():
    doc = husky()
    loc=doc['subsystems']['mobile_base']['localization']
    assert set(loc['pose']) == {'position', 'orientation'}
    assert all(x in loc['pose']['position'] for x in ('x_m', 'y_m', 'z_m'))
    assert validate(doc).valid
    assert abs(sum(x*x for x in loc['pose']['orientation'].values())-1.0) < 1e-9

@pytest.mark.parametrize('q',[
    {'x':0,'y':0,'z':0,'w':0},
    {'x':0,'y':0,'z':0.5,'w':0.5},
    {'x':0,'y':0,'z':1,'w':1},
])
def test_bad_quaternion_norm_rejected(q):
    doc=husky()
    doc['subsystems']['mobile_base']['localization']['pose']['orientation']=q
    assert 'STATE.QUATERNION_NORM' in codes(doc)


def test_near_unit_quaternion_tolerance():
    doc=husky()
    doc['subsystems']['mobile_base']['localization']['pose']['orientation']={'x':0,'y':0,'z':0,'w':0.9995}
    assert validate(doc).valid
    doc['subsystems']['mobile_base']['localization']['pose']['orientation']['w']=0.998
    assert 'STATE.QUATERNION_NORM' in codes(doc)


@pytest.mark.parametrize('field', ['frame_id','observed_at','pose'])
def test_known_localization_requires_complete_pose_context(field):
    doc=husky()
    del doc['subsystems']['mobile_base']['localization'][field]
    assert not validate(doc).valid


def test_yaw_only_pose_is_not_accepted():
    doc=husky()
    doc['subsystems']['mobile_base']['localization']['pose']={'x_m':1,'y_m':2,'yaw_rad':0.4}
    assert not validate(doc).valid


def test_localization_observation_time_independent_from_velocity():
    doc=husky()
    doc['subsystems']['mobile_base']['localization']['observed_at']='2026-10-19T11:59:00Z'
    doc['subsystems']['mobile_base']['velocity']['observed_at']='2026-10-19T12:00:00Z'
    ctx = dict(now=datetime(2026, 10, 19, 12, 0, 2, tzinfo=timezone.utc),
               require_fresh_observations=True, max_observation_age_s=10)
    r = validate(doc, **ctx)
    assert any(f.code=='STATE.STALE_OBSERVATION' and f.path=='subsystems.mobile_base.localization.observed_at' for f in r.findings)
    assert not any(f.code=='STATE.STALE_OBSERVATION' and f.path=='subsystems.mobile_base.velocity.observed_at' for f in r.findings)


def test_observation_cannot_postdate_snapshot():
    doc=husky()
    doc['subsystems']['mobile_base']['localization']['observed_at']='2026-10-19T12:00:05Z'
    assert 'STATE.OBSERVATION_AFTER_SNAPSHOT' in codes(doc)


def test_parent_mobile_base_timestamp_forbidden():
    doc=husky()
    doc['subsystems']['mobile_base']['observed_at']=doc['timestamp']
    assert not validate(doc).valid


def test_single_battery_has_one_independent_source_timestamp():
    doc = husky()
    source = doc['power']['sources'][0]
    assert source['power_id'] == 'base_battery'
    assert 'observed_at' in source and 'charge_percent' in source
    assert validate(doc).valid
    doc['power']['observed_at'] = doc['timestamp']
    assert not validate(doc).valid  # Summary is derived, not an observation.


def test_single_battery_requires_timestamp():
    doc = husky()
    del doc['power']['sources'][0]['observed_at']
    assert not validate(doc).valid


def test_single_external_power_timestamp():
    doc = husky()
    doc['power'] = {'status':'OK','sources':[{
        'power_id':'base_battery', 'supply_type':'EXTERNAL',
        'status':'OK','observed_at':doc['timestamp']}]}
    assert validate(doc).valid  # Structural validity without profile binding.
    doc['power']['sources'][0]['external'] = {'status':'AVAILABLE'}
    assert not validate(doc).valid


def test_two_sources_have_independent_times():
    doc = husky()
    doc['power'] = {'status':'DEGRADED','sources':[
      {'power_id':'base_battery','supply_type':'BATTERY','status':'OK',
       'charge_percent':80,'observed_at':'2026-10-19T11:59:59Z'},
      {'power_id':'arm_battery','supply_type':'BATTERY','status':'CRITICAL',
       'charge_percent':7,'observed_at':'2026-10-19T12:00:00Z'}]}
    assert validate(doc).valid
    bad = deepcopy(doc)
    del bad['power']['sources'][0]['observed_at']
    assert not validate(bad).valid
    bad = deepcopy(doc)
    bad['power']['observed_at'] = doc['timestamp']
    assert not validate(bad).valid
    bad = deepcopy(doc)
    bad['power']['sources'][0]['observed_at'] = '2026-10-19T12:01:00Z'
    assert 'STATE.OBSERVATION_AFTER_SNAPSHOT' in codes(bad)

def test_resolution_requests_missing_localization_timestamp():
    doc=husky()
    del doc['subsystems']['mobile_base']['localization']['observed_at']
    result=ResolutionEngine('ASSISTED', document_type='robot_state').resolve(doc)
    assert result.snapshot_outcome=='REJECT_SNAPSHOT'
    assert any(a.action=='REQUEST_SOURCE' and a.path=='subsystems.mobile_base.localization.observed_at' for a in result.actions)
    assert 'observed_at' not in result.candidate['subsystems']['mobile_base']['localization']


def test_localization_replacement_uses_schema_and_unavailable_helper():
    model = RobotState.from_dict(husky())
    original = model.to_dict()
    with pytest.raises(ContractValidationError):
        model.set_value('subsystems.mobile_base.localization', {
            'status': 'OK',
            'pose': {'x_m': 0, 'y_m': 0, 'yaw_rad': 0},
        })
    assert model.to_dict() == original
    model.set_value('subsystems.mobile_base.localization', {
        'status': 'OK',
        'frame_id': 'map',
        'pose': {'position': {'x_m': 1, 'y_m': 2, 'z_m': 3},
                 'orientation': {'x': 0, 'y': 0, 'z': 0, 'w': 1}},
        'observed_at': '2026-10-19T11:59:59Z',
    })
    assert model.mobile_base['localization']['pose']['position']['z_m'] == 3
    with pytest.warns(UserWarning, match='pose removed'):
        model.set_localization_unavailable('LOST', observed_at='2026-10-19T12:00:00Z')
    assert 'pose' not in model.mobile_base['localization']
