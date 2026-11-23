"""Contract-only execution lifecycle regression tests; no robot motion is issued."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pytest

from backbone_contracts.models.task import Task
from backbone_contracts.models.feedback import TaskFeedback
from backbone_contracts.models.robot_state import RobotState
from backbone_contracts.validation.schema_validator import SchemaValidator
from backbone_contracts.validation.task_contract_validator import TaskContractValidator
from backbone_contracts.validation.task_command_validator import TaskCommandValidator

EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'
SCHEMAS = SchemaValidator()


def example(relative: str) -> dict:
    return json.loads((EXAMPLES / relative).read_text())


def check(document: dict, schema: str) -> bool:
    return SCHEMAS.check(document, schema).valid


def test_task_accepted_by_snapshot_without_last_command():
    state = example('robot_states/robot_state.husky_task_ready.example.json')
    assert check(state, 'robot_state.schema.json')
    assert state['current_execution']['status'] == 'READY'
    assert RobotState(state).current_execution['execution_id'] == 'exec_navigation_001'
    state['last_command'] = {'command_id': 'fake', 'status': 'ACCEPTED'}
    assert not check(state, 'robot_state.schema.json')


def test_no_execution_is_represented_by_omission():
    state = example('robot_states/robot_state.husky_standby.json')
    assert check(state, 'robot_state.schema.json')
    assert RobotState(state).current_execution is None


@pytest.mark.parametrize('status', ['READY', 'STARTING', 'RUNNING', 'PAUSING', 'PAUSED',
                                     'RESUMING', 'CANCELING', 'CANCELED', 'VERIFYING',
                                     'COMPLETED', 'FAILED'])
def test_execution_status_values(status):
    state = example('robot_states/robot_state.husky_task_ready.example.json')
    state['current_execution']['status'] = status
    assert check(state, 'robot_state.schema.json')


def test_unknown_status_and_incomplete_binding_rejected():
    state = example('robot_states/robot_state.husky_task_ready.example.json')
    state['current_execution']['status'] = 'ACCEPTED'
    assert not check(state, 'robot_state.schema.json')
    state['current_execution']['status'] = 'RUNNING'
    del state['current_execution']['execution_id']
    assert not check(state, 'robot_state.schema.json')


def test_position_xyz_only_no_legacy_units():
    state = example('robot_states/robot_state.husky_task_ready.example.json')
    position = state['subsystems']['mobile_base']['localization']['pose']['position']
    assert set(position) == {'x', 'y', 'z'}
    position['x_m'] = position.pop('x')
    assert not check(state, 'robot_state.schema.json')


@pytest.mark.parametrize('path', [
    'feedback/event.command_ack.start.example.json',
    'feedback/event.execution.running.example.json',
    'feedback/event.task_rejection.example.json',
    'feedback/event.navigation.example.json',
])
def test_feedback_variants_validate(path):
    document = example(path)
    assert check(document, 'feedback.schema.json')
    assert TaskFeedback(document).event_type == document['event_type']


def test_command_ack_correlates_to_command_not_robot_state():
    ack = example('feedback/event.command_ack.start.example.json')
    command = example('commands/start.example.json')
    assert ack['data']['command_id'] == command['command_id']
    assert TaskFeedback(ack).command_id == command['command_id']
    assert ack['data']['status'] == 'ACCEPTED'
    reject = deepcopy(ack)
    reject['data']['status'] = 'REJECTED'
    assert not check(reject, 'feedback.schema.json')
    reject['data']['reason_code'] = 'STATE_MISMATCH'
    assert check(reject, 'feedback.schema.json')


def test_ack_not_execution_transition_and_no_stages_on_ack():
    ack = example('feedback/event.command_ack.start.example.json')
    ack['stage_state'] = 'RUNNING'
    assert not check(ack, 'feedback.schema.json')
    del ack['stage_state']
    ack['data']['status'] = 'RUNNING'
    assert not check(ack, 'feedback.schema.json')


def test_navigation_stage_complete_requires_goal_error():
    stage = example('feedback/event.navigation.example.json')
    stage['stage_state'] = 'COMPLETED'
    del stage['data']['goal_error']
    assert not check(stage, 'feedback.schema.json')


def test_ifc_target_is_optional_and_typed():
    task = example('tasks/inspection.ifc_targets.example.json')
    assert check(task, 'task.schema.json')
    assert Task(task).targets[0]['element_ref']['ifc_type'] == 'IfcWall'
    report = TaskContractValidator().check(task)
    assert any(f.code == 'TASK.IFC_TARGETS_UNRESOLVED' for f in report.findings)
    target = task['targets'][0]['element_ref']
    target['ifc_type'] = 'Wall'
    assert not check(task, 'task.schema.json')


def test_ifc_duplicate_alias_fails_cross_contract_validation():
    task = example('tasks/inspection.ifc_targets.example.json')
    duplicate = deepcopy(task['targets'][0])
    duplicate['element_ref']['global_id'] = 'ANOTHER_EXAMPLE_IFC_ID'
    task['targets'].append(duplicate)
    report = TaskContractValidator().check(task)
    assert any(f.code == 'TASK.DUPLICATE_TARGET_ID' for f in report.findings)


def test_command_snapshot_binding_conflict_rejected():
    task = example('tasks/navigation.example.json')
    state = example('robot_states/robot_state.husky_task_ready.example.json')
    state['timestamp'] = '2026-10-29T17:00:00Z'
    base = state['subsystems']['mobile_base']
    base['localization']['observed_at'] = '2026-10-29T17:00:00Z'
    if 'velocity' in base:
        base['velocity']['observed_at'] = '2026-10-29T17:00:00Z'
    state['faults']['observed_at'] = '2026-10-29T17:00:00Z'
    state['current_execution']['execution_id'] = 'other_execution'
    command = example('commands/start.example.json')
    report = TaskCommandValidator().check(command, task, execution_id='exec_navigation_001',
                                          current_state='READY', now='2026-10-29T17:00:01Z',
                                          max_age_s=60, robot_state=state)
    assert report['status'] == 'REJECTED'
    assert any('execution_id mismatch' in reason for reason in report['reasons'])
