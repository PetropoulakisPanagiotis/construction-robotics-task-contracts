"""STANDBY and state-aware command preflight: no physical dispatch authority."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pytest

from backbone_contracts.cli import main
from backbone_contracts.schema_registry import SchemaRegistry
from backbone_contracts.validation.robot_state_validator import RobotStateValidator
from backbone_contracts.validation.task_command_validator import TaskCommandValidator
from gui.services import check_command, guess_kind


EXAMPLES = Path(__file__).resolve().parent.parent / 'examples'
NOW = '2026-10-29T17:00:10Z'


def load(path):
    return json.loads((EXAMPLES / path).read_text(encoding='utf-8'))


def state():
    value = load('robot_states/robot_state.husky_fixed.json')
    value['timestamp'] = '2026-10-29T17:00:08Z'
    base = value['subsystems']['mobile_base']
    base['localization']['observed_at'] = value['timestamp']
    base['velocity']['observed_at'] = value['timestamp']
    value['faults']['observed_at'] = value['timestamp']
    for source in value.get('power', {}).get('sources', []):
        source['observed_at'] = value['timestamp']
    return value


def inputs(**changes):
    values = {'execution_id': 'exec_navigation_001', 'current_state': 'READY',
              'now': NOW, 'max_age_s': 60, 'max_state_age_s': 5}
    values.update(changes)
    return values


def check(snapshot, **changes):
    return TaskCommandValidator().check(load('commands/start.example.json'),
                                        load('tasks/navigation.example.json'),
                                        robot_state=snapshot, **inputs(**changes))


def test_standby_schema_and_example():
    document = load('robot_states/robot_state.husky_standby.json')
    assert document['schema_version'] == '2.12'
    assert not SchemaRegistry().validate_errors(document, 'robot_state.schema.json')
    assert RobotStateValidator().check(document).valid


def test_ready_all_disabled_warns_without_claiming_safety():
    document = state()
    document['subsystems']['mobile_base']['control_state'] = 'DISABLED'
    report = RobotStateValidator().check(document)
    assert any(f.code == 'STATE.READY_ALL_CONTROLLERS_DISABLED' and
               f.severity == 'WARNING' for f in report.findings)
    result = check(document)
    assert result['status'] == 'REJECTED'
    assert any(f['code'] == 'COMMAND.BASE_CONTROLLER_UNAVAILABLE' for f in result['findings'])


def test_standby_with_motion_is_semantically_invalid():
    document = state()
    document['operational_state'] = 'STANDBY'
    document['subsystems']['mobile_base']['motion_state'] = 'MOVING'
    report = RobotStateValidator().check(document)
    assert any(f.code == 'STATE.STANDBY_WITH_MOTION' for f in report.findings)
    assert not report.valid


def test_missing_state_does_not_pass_motion_preflight():
    result = check(None)
    assert result['status'] == 'REVIEW_REQUIRED'
    assert result['dispatch_authorized'] is False
    assert any(f['code'] == 'COMMAND.ROBOT_STATE_MISSING' for f in result['findings'])


def test_fresh_ready_base_is_only_eligible_for_executor_review():
    result = check(state())
    assert result['status'] == 'ELIGIBLE_FOR_EXECUTOR_REVIEW'
    assert result['runtime_command_issued'] is False
    assert result['dispatch_authorized'] is False
    assert result['robot_state_trust'] == 'UNAUTHENTICATED_OFFLINE'


@pytest.mark.parametrize('operational', ['STANDBY', 'ESTOP', 'FAULT', 'EXECUTING'])
def test_start_with_incompatible_operational_state_blocks(operational):
    document = state()
    document['operational_state'] = operational
    assert check(document)['status'] == 'REJECTED'


def test_stale_snapshot_or_observation_requires_review():
    document = state()
    document['timestamp'] = '2026-10-29T16:59:00Z'
    document['subsystems']['mobile_base']['localization']['observed_at'] = document['timestamp']
    assert check(document)['status'] == 'REVIEW_REQUIRED'
    good = state()
    good['subsystems']['mobile_base']['localization']['observed_at'] = '2026-10-29T16:59:00Z'
    assert check(good)['status'] == 'REVIEW_REQUIRED'


def test_wrong_robot_snapshot_requires_review_not_identity_inference():
    document = state()
    document['robot_id'] = 'other_robot'
    result = check(document)
    assert result['status'] == 'REVIEW_REQUIRED'
    assert any(f['code'] == 'COMMAND.ROBOT_ID_MISMATCH' for f in result['findings'])


def test_critical_fault_and_lost_localization_block():
    document = state()
    document['faults']['active'] = [{'code': 'MOTOR_FAULT', 'severity': 'CRITICAL'}]
    assert check(document)['status'] == 'REJECTED'
    document = state()
    document['subsystems']['mobile_base']['localization'] = {'status': 'LOST'}
    assert check(document)['status'] == 'REJECTED'


def test_degraded_localization_requires_review():
    document = state()
    document['subsystems']['mobile_base']['localization']['status'] = 'DEGRADED'
    assert check(document)['status'] == 'REVIEW_REQUIRED'


def test_invalid_age_and_malformed_known_commands_are_rejected():
    assert check(state(), max_state_age_s=True)['status'] == 'REJECTED'
    assert TaskCommandValidator().check(load('commands/start.example.json'),
        load('tasks/navigation.example.json'), robot_state=state(),
        known_commands=['not a command'], **inputs())['status'] == 'REJECTED'


@pytest.mark.parametrize('action,lifecycle', [('PAUSE', 'RUNNING'), ('CANCEL', 'PAUSED')])
def test_recovery_controls_are_not_blocked_by_missing_state(action, lifecycle):
    command = load('commands/start.example.json')
    command['action'] = action
    command['expected_state'] = lifecycle
    command['command_id'] = f'control_{action.lower()}'
    result = TaskCommandValidator().check(command, load('tasks/navigation.example.json'),
        robot_state=None, **inputs(current_state=lifecycle))
    assert result['status'] == 'ELIGIBLE_FOR_EXECUTOR_REVIEW'
    assert any(f['code'] == 'COMMAND.ROBOT_STATE_MISSING' for f in result['findings'])
    assert result['dispatch_authorized'] is False


def test_pause_with_standby_and_disabled_base_warns():
    command = load('commands/start.example.json')
    command.update(action='PAUSE', expected_state='RUNNING', command_id='pause_id')
    document = state()
    document['operational_state'] = 'STANDBY'
    document['subsystems']['mobile_base']['control_state'] = 'DISABLED'
    result = TaskCommandValidator().check(command, load('tasks/navigation.example.json'),
        robot_state=document, **inputs(current_state='RUNNING'))
    assert result['status'] == 'ELIGIBLE_FOR_EXECUTOR_REVIEW'
    assert any(f['code'] == 'COMMAND.OPERATIONAL_LIFECYCLE_MISMATCH' for f in result['findings'])


def test_resuming_requires_paused_robot_and_valid_base():
    command = load('commands/start.example.json')
    command.update(action='RESUME', expected_state='PAUSED', command_id='resume_id')
    document = state()
    document['operational_state'] = 'PAUSED'
    result = TaskCommandValidator().check(command, load('tasks/navigation.example.json'),
        robot_state=document, **inputs(current_state='PAUSED'))
    assert result['status'] == 'ELIGIBLE_FOR_EXECUTOR_REVIEW'


def test_gui_preflight_links_exact_task_and_does_not_dispatch():
    command = load('commands/start.example.json')
    assert guess_kind(command, 'command.json') == 'command'
    docs = [{'id': kind, 'path': kind + '.json', 'kind': kind,
             'text': json.dumps(value)} for kind, value in (
                 ('command', command), ('task', load('tasks/navigation.example.json')),
                 ('robot_state', state()))]
    report = check_command(docs, 'command', current_state='READY', now=NOW,
                           max_age_s=60, robot_state_id='robot_state', max_state_age_s=5)
    assert report['assessment']['status'] == 'ELIGIBLE_FOR_EXECUTOR_REVIEW'
    assert report['assessment']['dispatch_authorized'] is False
    docs[1]['text'] = json.dumps({**load('tasks/navigation.example.json'), 'task_id': 'other_task'})
    with pytest.raises(ValueError, match='exactly one loaded task'):
        check_command(docs, 'command', current_state='READY', now=NOW,
                      max_age_s=60, robot_state_id='robot_state')


def test_cli_command_preflight_state_option(tmp_path, capsys):
    source = tmp_path / 'state.json'
    source.write_text(json.dumps(state()), encoding='utf-8')
    command_path = EXAMPLES / 'commands/start.example.json'
    task_path = EXAMPLES / 'tasks/navigation.example.json'
    common = ['check-command', str(command_path), '--task', str(task_path),
              '--execution-id', 'exec_navigation_001', '--current-state', 'READY',
              '--now', NOW, '--max-age', '60']
    assert main(common) == 2
    missing = json.loads(capsys.readouterr().out)
    assert missing['status'] == 'REVIEW_REQUIRED'
    assert main(common + ['--robot-state', str(source), '--max-state-age', '5']) == 0
    actual = json.loads(capsys.readouterr().out)
    assert actual['status'] == 'ELIGIBLE_FOR_EXECUTOR_REVIEW'
    assert actual['dispatch_authorized'] is False
