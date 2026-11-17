"""Optional declared supply topology is validated without claiming electrical readiness."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pytest

from backbone_contracts import RobotProfile, RobotStateProfileContext, RobotStateValidator, StateContext
from backbone_contracts.errors import ContractValidationError
from backbone_contracts.validation.document_validator import RelatedDocumentValidator
from backbone_contracts.validation.robot_profile_validator import RobotProfileValidator


ROOT = Path(__file__).resolve().parents[1] / 'examples'


def profile():
    value = json.loads((ROOT / 'robot_profiles/husky_01_profile.json').read_text())
    value['power_system']['battery_packs'].append({'battery_id': 'arm_battery'})
    value['power_system']['supply_connections'] = [
        {'consumer_ref': {'kind': 'subsystem', 'id': 'base'},
         'power_source_ids': ['primary_battery']},
        {'consumer_ref': {'kind': 'subsystem', 'id': 'arm_01'},
         'power_source_ids': ['arm_battery']},
    ]
    return value


def report(value):
    return RobotProfileValidator().check(value)


def codes(value):
    return {item.code for item in report(value).findings}


def test_profile_connections_are_optional_and_projected_exactly():
    value = profile()
    assert report(value).valid
    model = RobotProfile(value)
    assert model.supply_connections == value['power_system']['supply_connections']
    context = RobotStateProfileContext.from_profile(value)
    assert context.data['supply_connections'] == value['power_system']['supply_connections']
    assert len(context.data['power_sources']) == 2

    without = deepcopy(value)
    without['power_system'].pop('supply_connections')
    assert report(without).valid
    assert 'supply_connections' not in RobotStateProfileContext.from_profile(without).data
    without.pop('power_system')
    assert report(without).valid
    assert 'power_sources' not in RobotStateProfileContext.from_profile(without).data


def test_unknown_power_source_rejected_even_without_capabilities():
    value = profile()
    value['power_system']['supply_connections'][1]['power_source_ids'] = ['phantom_battery']
    assert 'POWER.UNKNOWN_SOURCE' in codes(value)
    assert not RelatedDocumentValidator('robot_profile').check(value).valid
    with pytest.raises(ContractValidationError):
        RobotStateProfileContext.from_profile(value)
    with pytest.raises(ContractValidationError):
        RobotProfile(value).update({'/power_system/supply_connections/0/power_source_ids/0': 'not_registered'})


def test_unknown_subsystem_rejected_and_context_rejects_direct_edits():
    value = profile()
    value['power_system']['supply_connections'][1]['consumer_ref']['id'] = 'arm_99'
    assert 'POWER.UNKNOWN_CONSUMER' in codes(value)
    with pytest.raises(ContractValidationError):
        RobotStateProfileContext.from_profile(value)

    valid = RobotStateProfileContext.from_profile(profile())
    context = deepcopy(valid.data)
    context['supply_connections'][1]['consumer_ref']['id'] = 'other_arm'
    with pytest.raises(ContractValidationError):
        RobotStateProfileContext.from_dict(context)


def test_duplicate_power_ids_across_battery_and_external_sources():
    value = profile()
    value['power_system']['external_power_sources'].append({'source_id': 'arm_battery'})
    assert 'POWER.DUPLICATE_SOURCE' in codes(value)
    with pytest.raises(ContractValidationError):
        RobotStateProfileContext.from_profile(value)


def test_duplicate_consumer_rejected():
    value = profile()
    value['power_system']['supply_connections'][1]['consumer_ref']['id'] = 'base'
    assert 'POWER.DUPLICATE_CONSUMER' in codes(value)


def test_malformed_connection_rejected_by_schema():
    value = profile()
    value['power_system']['supply_connections'][0]['power_source_ids'] = []
    assert not report(value).valid
    value = profile()
    value['power_system']['supply_connections'][0]['power_source_ids'] = ['primary_battery', 'primary_battery']
    assert not report(value).valid
    value = profile()
    value['power_system']['supply_connections'][0]['consumer_ref']['kind'] = 'compute'
    assert not report(value).valid
    value = profile()
    value['power_system']['supply_connections'][0]['unexpected'] = True
    assert not report(value).valid


def test_critical_arm_battery_not_false_block_for_base():
    context = RobotStateProfileContext.load(
        ROOT / 'robot_states/profile_contexts/mobile_manipulator_dual_power.profile_context.json')
    assert context.data['supply_connections'][0]['power_source_ids'] == ['base_battery']
    assert context.data['supply_connections'][1]['power_source_ids'] == ['arm_battery']
    state = json.loads((ROOT / 'robot_states/robot_state.mobile_manipulator_dual_power.json').read_text())
    result = RobotStateValidator().check(state, context=StateContext(profile=context))
    assert result.valid, result
    assert state['power']['sources'][1]['status'] == 'CRITICAL'
    assert result.decision != 'REJECTED'


def test_context_rejects_declaration_without_power_sources():
    context = deepcopy(RobotStateProfileContext.from_profile(profile()).data)
    context.pop('power_sources')
    with pytest.raises(ContractValidationError):
        RobotStateProfileContext.from_dict(context)


def test_gui_reports_invalid_power_reference_without_capabilities():
    from gui.services import validate_workspace
    value = profile()
    value['power_system']['supply_connections'][0]['power_source_ids'] = ['missing_source']
    output = validate_workspace([{'id': 'profile_1', 'kind': 'robot_profile',
                                  'path': 'robot_profile.json', 'text': json.dumps(value)}])
    assert output['summary']['rejected'] == 1
    findings = output['documents'][0]['report']['findings']
    assert any(item['code'] == 'POWER.UNKNOWN_SOURCE' for item in findings)
