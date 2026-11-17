"""Composite task contracts share Task identity but never child evidence or actuator ownership."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import json

import pytest

from backbone_contracts.cli import main
from backbone_contracts.models.task import Task
from backbone_contracts.resolution.engine import ResolutionEngine
from backbone_contracts.schema_registry import SchemaRegistry
from backbone_contracts.storage.contract_catalog import ContractCatalog
from backbone_contracts.validation.composite_task_validator import (
    CompositeTaskValidator, CompositeExecutionValidator)
from backbone_contracts.validation.task_command_validator import TaskCommandValidator
from backbone_contracts.validation.task_contract_validator import TaskContractValidator
from backbone_contracts.verification.task_outcome import TaskOutcomeEvaluator

EXAMPLES = Path(__file__).resolve().parent.parent / 'examples'


def read(name):
    return json.loads((EXAMPLES / name).read_text(encoding='utf-8'))


def inputs():
    task = read('tasks/composite.inspect_and_deliver.example.json')
    binding = read('execution_bindings/composite.inspect_and_deliver.example.json')
    inspection = read('tasks/inspection.example.json')
    transport = read('tasks/transport.example.json')
    return task, binding, inspection, transport


def outcome_inputs(task, binding, children):
    return dict(execution_id=binding['execution_id'],
                started_at='2026-10-29T17:00:00Z',
                evaluated_at='2026-10-29T17:30:00Z',
                max_feedback_age_s=300,
                children=children, execution_bindings=binding)


def good_child_result(child, execution_id, evaluated_at):
    return {'task_id':child['task_id'], 'task_revision':child['task_revision'],
            'robot_id':child['robot_id'], 'execution_id':execution_id,
            'evaluated_at': evaluated_at, 'outcome':'VERIFIED_COMPLETED',
            'contract':{'decision':'VALID'}, 'reporting':{'status':'COMPLETED'},
            'verification':{'status':'PASS'}}


def test_schema_and_model_composition():
    task, binding, *_ = inputs()
    assert Task(task).is_composite
    assert len(Task(task).steps) == 2
    assert task['schema_version'] == '1.9'
    assert 'completion' not in task
    assert len(SchemaRegistry().schemas) >= 63
    assert not SchemaRegistry().validate_errors(binding, 'composite_execution.schema.json')
    assert ResolutionEngine(document_type='composite_execution').contract.document_type == 'composite_execution'
    for name in ('navigation', 'transport', 'inspection'):
        assert Task(read('tasks/' + name + '.example.json')).task_type == name


def test_composite_requires_new_version_and_excludes_simple_payload():
    task, *_ = inputs()
    old = deepcopy(task)
    old['schema_version'] = '1.7'
    assert SchemaRegistry().validate_errors(old, 'task.schema.json')
    obsolete = deepcopy(task)
    obsolete['completion'] = {'require_verified_children': True}
    assert SchemaRegistry().validate_errors(obsolete, 'task.schema.json')
    from backbone_contracts.errors import ContractValidationError
    with pytest.raises(ContractValidationError, match='completion'):
        Task(obsolete)
    assert not TaskContractValidator().check(obsolete).valid
    assert 'completion' not in ResolutionEngine(document_type='task').contract.allowed_paths
    mixed = deepcopy(task)
    mixed['goal_pose'] = read('tasks/navigation.example.json')['goal_pose']
    assert SchemaRegistry().validate_errors(mixed, 'task.schema.json')


def test_duplicate_step_and_dependency_cycle_rejected():
    task, *_ = inputs()
    duplicate = deepcopy(task)
    duplicate['steps'][1]['step_id'] = 'inspect_material'
    assert not CompositeTaskValidator().check(duplicate).valid
    cyclic = deepcopy(task)
    cyclic['steps'][0]['depends_on'] = ['deliver_material']
    assert any(f.code == 'TASK.DEPENDENCY_CYCLE' for f in CompositeTaskValidator().check(cyclic).findings)


def test_references_missing_or_revision_mismatch_never_pass():
    task, _, inspection, transport = inputs()
    unknown = CompositeTaskValidator().check(task)
    assert unknown.decision == 'REVIEW_REQUIRED'
    missing = CompositeTaskValidator().check(task, children=[inspection])
    assert any(f.code == 'TASK.CHILD_MISSING' for f in missing.findings)
    wrong = deepcopy(transport)
    wrong['task_revision'] = 999
    assert CompositeTaskValidator().check(task, children=[inspection, wrong]).decision == 'REVIEW_REQUIRED'


def test_child_robot_and_recursive_reference_rejected():
    task, _, inspection, transport = inputs()
    modified = deepcopy(inspection)
    modified['robot_id'] = 'other_robot'
    assert any(f.code == 'TASK.CHILD_ROBOT' for f in CompositeTaskValidator().check(task, children=[modified, transport]).findings)
    recursion = deepcopy(task)
    recursion['steps'][0]['task_ref'] = {'task_id':task['task_id'], 'task_revision':task['task_revision']}
    assert any(f.code == 'TASK.COMPOSITE_CYCLE' for f in CompositeTaskValidator().check(recursion).findings)


def test_bindings_unique_execution_and_attempt_numbers():
    task, bindings, *_ = inputs()
    assert CompositeExecutionValidator().check(task, bindings).decision == 'VALID'
    broken = deepcopy(bindings)
    broken['bindings'][1]['execution_id'] = broken['bindings'][0]['execution_id']
    assert any(f.code == 'EXEC.EXECUTION_REUSE' for f in CompositeExecutionValidator().check(task, broken).findings)
    broken = deepcopy(bindings)
    broken['bindings'][1]['task_revision'] = 99
    assert any(f.code == 'EXEC.CHILD_REVISION' for f in CompositeExecutionValidator().check(task, broken).findings)
    broken = deepcopy(bindings)
    broken['bindings'][0]['bound_at'] = '2030-10-29T17:00:00Z'
    assert any(f.code == 'EXEC.TIME_IN_FUTURE' for f in CompositeExecutionValidator().check(task, broken,
        evaluated_at='2026-10-29T17:30:00Z').findings)


def test_retries_have_separate_attempts_and_executions():
    task, bindings, *_ = inputs()
    retry = deepcopy(bindings['bindings'][1])
    retry.update(execution_id='exec_transport_retry_002', attempt=2, bound_at='2026-10-29T17:25:00Z')
    bindings['bindings'].append(retry)
    assert CompositeExecutionValidator().check(task, bindings).valid
    retry['attempt'] = 1
    assert any(f.code == 'EXEC.ATTEMPT_DUPLICATE' for f in CompositeExecutionValidator().check(task, bindings).findings)


def test_parent_start_routes_to_coordinator_not_robot():
    task, bindings, inspection, *_ = inputs()
    command = read('commands/start.composite.example.json')
    kwargs = dict(execution_id='exec_parent_001', current_state='READY',
                  now='2026-10-29T17:00:05Z', max_age_s=60)
    result = TaskCommandValidator().check(command, task, **kwargs)
    assert result['status'] == 'ELIGIBLE_FOR_COORDINATOR_REVIEW'
    assert result['target'] == 'BACKBONE_COORDINATOR'
    assert result['motion_command_permitted'] is False
    assert result['runtime_command_issued'] is False
    assert TaskCommandValidator().check(command, task, **kwargs,
                                        known_commands=[command])['status'] == 'DUPLICATE'
    child = dict(command, command_id='child_cmd', task_id=inspection['task_id'],
                 task_revision=inspection['task_revision'], execution_id='exec_inspection_001')
    assert TaskCommandValidator().check(child, inspection, execution_id='exec_inspection_001',
        current_state='READY', now='2026-10-29T17:00:05Z', max_age_s=60,
        parent_task=task, parent_bindings=bindings, step_id='inspect_material')['status'] == 'REVIEW_REQUIRED'
    assert TaskCommandValidator().check(child, inspection, execution_id='exec_inspection_001',
        current_state='READY', now='2026-10-29T17:00:05Z', max_age_s=60,
        parent_task=task, parent_bindings=bindings, step_id='deliver_material')['status'] == 'REJECTED'


def test_parent_feedback_is_rejected_and_missing_outcomes_are_unknown():
    task, bindings, inspection, transport = inputs()
    validator = TaskOutcomeEvaluator()
    kwargs = outcome_inputs(task, bindings, [inspection, transport])
    report = validator.evaluate(task, [], **kwargs)
    assert report['outcome'] != 'VERIFIED_COMPLETED'
    assert report['verification']['status'] == 'UNKNOWN'
    with pytest.raises(ValueError, match='cannot consume'):
        validator.evaluate(task, [{'task_id':task['task_id']}], **kwargs)


def test_untrusted_claimed_pass_is_not_parent_success():
    task, bindings, inspection, transport = inputs()
    outcome_map = {
        'exec_inspection_001':good_child_result(inspection,'exec_inspection_001','2026-10-29T17:12:00Z'),
        'exec_transport_001':good_child_result(transport,'exec_transport_001','2026-10-29T17:25:00Z')}
    result = TaskOutcomeEvaluator().evaluate(task, [],
        **outcome_inputs(task, bindings, [inspection, transport]), child_outcomes=outcome_map)
    assert result['outcome'] != 'VERIFIED_COMPLETED'
    assert result['verification']['status'] == 'UNKNOWN'


def test_verified_outcomes_require_consistent_companions_and_order():
    task, binding, inspection, _ = inputs()
    # Same child task definition is used twice with distinct step occurrences.
    task['steps'][1]['task_ref'] = task['steps'][0]['task_ref'].copy()
    binding['bindings'][1]['task_id'] = inspection['task_id']
    binding['bindings'][1]['task_revision'] = inspection['task_revision']
    profile=read('robot_profiles/husky_01_profile.json')
    caps=read('capabilities/husky_01_capabilities.json')
    zones=read('semantic_zones/semantic_zones.json')
    context=read('operating_contexts/husky_01_operating_context.json')
    issues=read('issue_policies/issue_policies.example.json')
    rule=read('verification_rules/inspection_verification_rule.json')
    companions=dict(profile=profile, capabilities=caps, zones=zones,
                    operating_context=context, issue_policies=issues,
                    rules={rule['verification_rule_id']: rule},
                    verification_policies={
                        ('policy_' + inspection['task_id'], 1):
                        read('verification_policies/policy.inspection.example.json')},
                    verified_zone_presence=frozenset([inspection['target_zone_ref']]))
    validated=TaskContractValidator().check(task, children=[inspection], **companions)
    assert validated.decision == 'VALID', validated
    results={'exec_inspection_001':good_child_result(inspection, 'exec_inspection_001','2026-10-29T17:10:00Z'),
             'exec_transport_001':good_child_result(inspection, 'exec_transport_001','2026-10-29T17:25:00Z')}
    kwargs=outcome_inputs(task,binding,[inspection])
    evaluator=TaskOutcomeEvaluator()
    positive=evaluator.evaluate(task, [], **kwargs, child_outcomes=results,
                                trusted_child_execution_ids=frozenset(results), **companions)
    assert positive['outcome'] == 'VERIFIED_COMPLETED', positive
    assert positive['verification']['status'] == 'PASS'
    bad=deepcopy(results)
    bad['exec_inspection_001']['evaluated_at']='2026-10-29T17:20:00Z'
    result=evaluator.evaluate(task, [], **kwargs, child_outcomes=bad,
                              trusted_child_execution_ids=frozenset(results), **companions)
    assert result['outcome'] != 'VERIFIED_COMPLETED'
    tied=deepcopy(results)
    tied['exec_inspection_001']['evaluated_at']='2026-10-29T17:15:00Z'
    tied_result=evaluator.evaluate(task, [], **kwargs, child_outcomes=tied,
                                   trusted_child_execution_ids=frozenset(results), **companions)
    assert tied_result['outcome'] != 'VERIFIED_COMPLETED'
    wrong=deepcopy(results)
    wrong['exec_transport_001']['task_revision']=999
    result=evaluator.evaluate(task, [], **kwargs, child_outcomes=wrong,
                              trusted_child_execution_ids=frozenset(results), **companions)
    assert result['outcome'] != 'VERIFIED_COMPLETED'


def test_registry_cli_and_snapshot(tmp_path):
    task, binding, *_=inputs()
    reg=ContractCatalog(tmp_path/'registry')
    assert reg.register('task',task)['status']=='REGISTERED_OFFLINE_ONLY'
    assert reg.register('composite_execution',binding)['status']=='REGISTERED_OFFLINE_ONLY'
    with pytest.raises(FileExistsError):
        reg.register('composite_execution',binding)
    src=tmp_path/'bindings.json'
    src.write_text(json.dumps(binding))
    assert main(['validate','composite_execution',str(src)])==0
    assert main(['snapshot','composite_execution',str(src)])==0
    assert main(['check-composite-execution',str(EXAMPLES/'tasks/composite.inspect_and_deliver.example.json'),str(src),
                 '--started-at','2026-10-29T17:00:00Z','--evaluated-at','2026-10-29T17:30:00Z'])==0
    assert main(['check-command',str(EXAMPLES/'commands/start.composite.example.json'),
                 '--task',str(EXAMPLES/'tasks/composite.inspect_and_deliver.example.json'),
                 '--execution-id','exec_parent_001','--current-state','READY','--now','2026-10-29T17:00:05Z','--max-age','60'])==0

@pytest.mark.parametrize('action,current_state', [
    ('START','READY'), ('PAUSE','RUNNING'), ('RESUME','PAUSED'),
    ('CANCEL','READY'), ('CANCEL','RUNNING'), ('CANCEL','PAUSED')])
def test_every_parent_control_action_is_coordinator_only(action, current_state):
    parent, *_ = inputs()
    command = read('commands/start.composite.example.json')
    command['action'] = action
    command['expected_state'] = current_state
    command['command_id'] = 'ctrl_' + action.lower() + '_' + current_state.lower()
    result = TaskCommandValidator().check(command, parent,
        execution_id='exec_parent_001', current_state=current_state,
        now='2026-10-29T17:00:05Z', max_age_s=60)
    assert result['status'] == 'ELIGIBLE_FOR_COORDINATOR_REVIEW'
    assert result['target'] == 'BACKBONE_COORDINATOR'
    assert result['motion_command_permitted'] is False
    assert result['runtime_command_issued'] is False


def test_cli_child_resolution_and_offline_aggregation_are_fail_closed(capsys):
    parent = EXAMPLES / 'tasks/composite.inspect_and_deliver.example.json'
    children = EXAMPLES / 'tasks'
    result = main(['check-task', str(parent), '--children-dir', str(children)])
    assert result == 2
    review = json.loads(capsys.readouterr().out)
    assert review['decision'] == 'REVIEW_REQUIRED'
    assert review['runtime_admission'] == 'NOT_ASSESSED'
    code = main(['evaluate-task', str(parent), '--children-dir', str(children),
        '--execution-bindings', str(EXAMPLES/'execution_bindings/composite.inspect_and_deliver.example.json'),
        '--execution-id', 'exec_parent_001', '--started-at', '2026-10-29T17:00:00Z',
        '--evaluated-at', '2026-10-29T17:30:00Z', '--max-feedback-age', '300'])
    assert code == 2
    result = json.loads(capsys.readouterr().out)
    assert result['outcome'] != 'VERIFIED_COMPLETED'
    assert result['evidence_authentication'] == 'NOT_AVAILABLE_OFFLINE'


def test_binding_local_validation_catches_duplicate_before_registry_or_save(tmp_path):
    from backbone_contracts.models.composite_execution import CompositeExecution
    from backbone_contracts.validation.document_validator import RelatedDocumentValidator
    _, binding, *_ = inputs()
    invalid = deepcopy(binding)
    invalid['bindings'][1]['execution_id'] = invalid['bindings'][0]['execution_id']
    report = RelatedDocumentValidator('composite_execution').check(invalid)
    assert any(f.code == 'EXEC.EXECUTION_REUSE' for f in report.findings)
    assert not report.valid
    from backbone_contracts.errors import ContractValidationError
    with pytest.raises(ContractValidationError):
        CompositeExecution(invalid).save(tmp_path / 'invalid.json')
    assert not (tmp_path / 'invalid.json').exists()
