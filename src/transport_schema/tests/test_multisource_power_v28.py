"""Breaking contract v2.8: optional root power with identified sources."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pytest

from backbone_contracts import RobotState, RobotStateValidator, RobotStateProfileContext, StateContext, SchemaRegistry
from backbone_contracts.errors import ContractValidationError
from backbone_contracts.resolution import ResolutionEngine
from backbone_contracts.storage.profile_repository import ProfileRepository

EX = Path(__file__).resolve().parents[1] / 'examples' / 'robot_states'


def fixture(name):
    return json.loads((EX / name).read_text())


def profile(name):
    return RobotStateProfileContext.load(EX/'profile_contexts'/name)


def test_schema_structure_version_and_required_nonempty_subsystems():
    schema = SchemaRegistry().schemas['robot_state.schema.json']
    assert schema['properties']['schema_version']['const'] == '2.12'
    assert 'power' not in schema['required']
    assert 'power' not in schema['properties']['subsystems']['properties']
    assert schema['properties']['subsystems']['minProperties'] == 1
    assert 'required' not in schema['properties']['subsystems']
    doc = fixture('robot_state.husky_fixed.json')
    doc['subsystems'] = {}
    assert not RobotStateValidator().check(doc).valid
    doc['power']['sources'].append({'power_id':'another_battery', 'supply_type':'BATTERY',
                                    'status':'OK','observed_at':doc['timestamp']})
    assert not RobotStateValidator().check(doc).valid  # power is not a functional subsystem


def test_power_optional_even_if_declared_in_profile():
    doc = fixture('robot_state.husky_fixed.json')
    doc.pop('power')
    ctx = StateContext(profile=profile('husky_fixed.profile_context.json'))
    report = RobotStateValidator().check(doc, context=ctx)
    assert report.valid, report
    assert ResolutionEngine('ASSISTED', document_type='robot_state').resolve(doc,context=ctx).candidate.get('power') is None
    assert RobotState.from_dict(doc,context=ctx).power is None


def test_two_battery_example_profile_valid_and_accessible():
    doc=fixture('robot_state.mobile_manipulator_dual_power.json')
    ctx=StateContext(profile=profile('mobile_manipulator_dual_power.profile_context.json'))
    r=RobotStateValidator().check(doc,context=ctx)
    assert r.valid, r
    assert len(RobotState.from_dict(doc,context=ctx).power['sources'])==2
    assert doc['power']['status']=='DEGRADED'
    assert doc['power']['sources'][1]['status']=='CRITICAL'


def test_missing_one_declared_source_is_blocked_if_power_reported():
    doc=fixture('robot_state.mobile_manipulator_dual_power.json')
    doc['power']['sources'].pop()
    ctx=StateContext(profile=profile('mobile_manipulator_dual_power.profile_context.json'))
    r=RobotStateValidator().check(doc,context=ctx)
    assert not r.valid
    assert any(x.code=='STATE.POWER_SOURCE_SET' for x in r.findings)


def test_duplicate_reported_power_id_blocked_even_without_profile():
    doc=fixture('robot_state.mobile_manipulator_dual_power.json')
    doc['power']['sources'][1]['power_id']='base_battery'
    r=RobotStateValidator().check(doc)
    assert not r.valid
    assert any(x.code=='STATE.DUPLICATE_POWER_ID' for x in r.findings)


def test_profile_duplicate_power_id_rejected():
    doc=fixture('robot_state.mobile_manipulator_dual_power.json')
    ctx=fixture('profile_contexts/mobile_manipulator_dual_power.profile_context.json')
    ctx['power_sources'][1]['power_id']='base_battery'
    with pytest.raises(ContractValidationError):
        RobotStateProfileContext.from_dict(ctx)


def test_source_type_mismatch_rejected_against_profile():
    doc=fixture('robot_state.mobile_manipulator_dual_power.json')
    doc['power']['sources'][1]['supply_type']='EXTERNAL'
    doc['power']['sources'][1].pop('charge_percent')  # Structurally valid
    ctx=StateContext(profile=profile('mobile_manipulator_dual_power.profile_context.json'))
    r=RobotStateValidator().check(doc,context=ctx)
    assert not r.valid
    assert any(x.code=='STATE.POWER_TYPE_MISMATCH' for x in r.findings)


def test_power_optional_but_nonempty_when_provided():
    doc=fixture('robot_state.husky_fixed.json')
    doc['power']['sources']=[]
    assert not RobotStateValidator().check(doc).valid
    doc['power']=None
    assert not RobotStateValidator().check(doc).valid


def test_critical_source_contradicts_ok_summary():
    doc=fixture('robot_state.mobile_manipulator_dual_power.json')
    doc['power']['status']='OK'
    r=RobotStateValidator().check(doc)
    assert not r.valid
    assert any(x.code=='STATE.POWER_SUMMARY_CONFLICT' for x in r.findings)


def test_power_unknown_is_not_verified_health():
    doc=fixture('robot_state.husky_fixed.json')
    doc['power']['sources'][0]['status']='UNKNOWN'
    doc['power']['status']='UNKNOWN'
    r=RobotStateValidator().check(doc)
    assert r.valid
    assert r.decision=='REVIEW_REQUIRED'
    assert any(x.code=='STATE.POWER_UNVERIFIED' for x in r.findings)


def test_power_source_timestamp_is_checked_against_snapshot():
    doc=fixture('robot_state.husky_fixed.json')
    doc['power']['sources'][0]['observed_at']='2026-10-19T12:10:00Z'
    r=RobotStateValidator().check(doc)
    assert not r.valid
    assert any(x.code=='STATE.OBSERVATION_AFTER_SNAPSHOT' and x.path=='power.sources.0.observed_at' for x in r.findings)


def test_unlisted_power_without_registered_sources_rejected():
    doc=fixture('robot_state.husky_fixed.json')
    ctx=fixture('profile_contexts/husky_fixed.profile_context.json')
    ctx.pop('power_sources')
    r=RobotStateValidator().check(doc,context=StateContext(profile=RobotStateProfileContext.from_dict(ctx)))
    assert not r.valid
    assert any(x.code=='STATE.POWER_SOURCE_SET' for x in r.findings)


def test_demo_registry_context_revision_and_digest():
    root=Path(__file__).resolve().parents[1]
    rep=ProfileRepository(root)
    active=rep.active('husky_01')
    assert active.data['context_version']=='1.2'
    assert active.data['profile_revision']=='config_02'
    assert rep.revision('husky_01','config_02').data==active.data
    assert not (root/'docs/legacy_profile_contexts').exists()
