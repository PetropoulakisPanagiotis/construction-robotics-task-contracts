"""GUI adapter integration checks formerly embedded in library regression modules.

The library regression tests must not depend on gui.services. The adapter tests
remain here and exercise the same compatibility and fail-closed behavior.
"""
from __future__ import annotations

from copy import deepcopy
import json

import pytest

from gui.services import check_command, guess_kind, validate_workspace


NOW = '2026-10-29T17:00:10Z'


def fresh_state(contract_example):
    state = contract_example('robot_states/robot_state.husky_fixed.json')
    state['timestamp'] = '2026-10-29T17:00:08Z'
    base = state['subsystems']['mobile_base']
    base['localization']['observed_at'] = state['timestamp']
    base['velocity']['observed_at'] = state['timestamp']
    state['faults']['observed_at'] = state['timestamp']
    for source in state.get('power', {}).get('sources', []):
        source['observed_at'] = state['timestamp']
    return state


def connected_profile(contract_example):
    profile = contract_example('robot_profiles/husky_01_profile.json')
    profile['power_system']['battery_packs'].append({'battery_id': 'arm_battery'})
    profile['power_system']['supply_connections'] = [
        {'consumer_ref': {'kind': 'subsystem', 'id': 'base'},
         'power_source_ids': ['primary_battery']},
        {'consumer_ref': {'kind': 'subsystem', 'id': 'arm_01'},
         'power_source_ids': ['arm_battery']},
    ]
    return profile


def test_gui_validates_registration_cross_file_without_evidence_trust(contract_example):
    zones = contract_example('semantic_zones/semantic_zones.json')
    resources = {d['environment_id']: d for d in (
        contract_example('environment_resources/env_lab.json'),
        contract_example('environment_resources/env_site.json'),
        contract_example('environment_resources/env_ground_floor.json'))}
    reg = contract_example('spatial_registrations/REG_LAB_BIM_TO_F0.example.json')
    docs = [zones, *resources.values(), reg]
    names = ['zones', *resources, 'reg']
    workspace = [{'id': n, 'path': n + '.json', 'kind': 'auto', 'text': json.dumps(obj)}
                 for n, obj in zip(names, docs)]
    result = validate_workspace(workspace)
    registration = next(x for x in result['documents'] if x['kind'] == 'spatial_registration')
    assert registration['report']['decision'] == 'REVIEW_REQUIRED'
    bad = deepcopy(workspace)
    bad[-1]['text'] = json.dumps({**reg, 'target': {**reg['target'], 'resource_revision': 99}})
    result = validate_workspace(bad)
    registration = next(x for x in result['documents'] if x['kind'] == 'spatial_registration')
    assert registration['report']['decision'] == 'REJECTED'


def test_gui_preflight_links_exact_task_and_does_not_dispatch(contract_example, workspace_entry):
    command = contract_example('commands/start.example.json')
    assert guess_kind(command, 'command.json') == 'command'
    docs = [workspace_entry('command', command, identity='command', path='command.json'),
            workspace_entry('task', contract_example('tasks/navigation.example.json'),
                            identity='task', path='task.json'),
            workspace_entry('robot_state', fresh_state(contract_example),
                            identity='robot_state', path='robot_state.json')]
    report = check_command(docs, 'command', current_state='READY', now=NOW,
                           max_age_s=60, robot_state_id='robot_state', max_state_age_s=5)
    assert report['assessment']['status'] == 'ELIGIBLE_FOR_EXECUTOR_REVIEW'
    assert report['assessment']['dispatch_authorized'] is False
    task = contract_example('tasks/navigation.example.json')
    docs[1]['text'] = json.dumps({**task, 'task_id': 'other_task'})
    with pytest.raises(ValueError, match='exactly one loaded task'):
        check_command(docs, 'command', current_state='READY', now=NOW,
                      max_age_s=60, robot_state_id='robot_state')


def test_gui_reports_invalid_power_reference_without_capabilities(contract_example, workspace_entry):
    value = connected_profile(contract_example)
    value['power_system']['supply_connections'][0]['power_source_ids'] = ['missing_source']
    output = validate_workspace([
        workspace_entry('robot_profile', value, identity='profile_1', path='robot_profile.json')])
    assert output['summary']['rejected'] == 1
    findings = output['documents'][0]['report']['findings']
    assert any(item['code'] == 'POWER.UNKNOWN_SOURCE' for item in findings)


def test_gui_reports_missing_processing_input(contract_example, workspace_entry):
    task = contract_example('tasks/inspection.example.json')
    capabilities = contract_example('capabilities/husky_01_capabilities.json')
    feedback = contract_example('feedback/inspection.two_sources.example.json')
    # Feedback remains invalid for cross-document provenance without depth capture.
    entries = [task, capabilities, feedback[0], feedback[2]]
    files = [workspace_entry(kind, value, identity=str(i), path=f'test_{i}.json')
             for i, (kind, value) in enumerate(zip(
                 ['task', 'capabilities', 'feedback', 'feedback'], entries))]
    result = validate_workspace(files)
    assert 'GUI.INSPECTION_INPUT' in str(result)


def test_gui_identifies_evidence_records_and_bindings(contract_example):
    record = contract_example('feedback/navigation.evidence_record.example.json')
    binding = contract_example('feedback/navigation.evidence_binding.example.json')
    assert guess_kind(record) == 'evidence_record'
    assert guess_kind(binding) == 'evidence_binding'
