"""Task integration without ROS, accepted execution state, or fabricated evidence."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pytest

from backbone_contracts.models.task import Task
from backbone_contracts.models.feedback import TaskFeedback
from backbone_contracts.schema_registry import SchemaRegistry
from backbone_contracts.storage.json_codec import strict_json_loads, strict_json_value_loads
from backbone_contracts.storage.contract_catalog import ContractCatalog
from backbone_contracts.resolution.engine import ResolutionEngine
from backbone_contracts.validation.task_contract_validator import TaskContractValidator
from backbone_contracts.validation.task_command_validator import TaskCommandValidator
from backbone_contracts.validation.document_validator import RelatedDocumentValidator
from backbone_contracts.verification.task_outcome import TaskOutcomeEvaluator
from backbone_contracts.cli import main

EXAMPLES = Path(__file__).resolve().parent.parent / 'examples'


def document(path):
    return strict_json_value_loads((EXAMPLES / path).read_text())


@pytest.mark.parametrize('family,path', [
    ('task','tasks/navigation.example.json'),
    ('task','tasks/transport.example.json'),
    ('task','tasks/inspection.example.json'),
    ('command','commands/start.example.json'),
    ('feedback','feedback/event.navigation.example.json'),
    ('issue_policies','issue_policies/issue_policies.example.json'),
    ('verification_policy','verification_policies/verification_policy.example.json'),
])
def test_imported_document_examples_are_structurally_valid(family, path):
    assert not SchemaRegistry().validate_errors(document(path), family + '.schema.json')


def test_all_new_resolver_configs_are_loadable():
    for family in ('task','command','feedback','issue_policies','verification_policy',
                   'evidence_record'):
        engine = ResolutionEngine(document_type=family)
        assert engine.contract.document_type == family


def test_task_model_cli_and_immutable_revision(tmp_path):
    original = EXAMPLES / 'tasks/navigation.example.json'
    target = tmp_path / 'draft.json'
    target.write_bytes(original.read_bytes())
    assert Task.load(target).task_revision == 4
    assert main(['snapshot','task',str(target)]) == 0
    assert main(['set','task',str(target),'/description','revised','--string','--create']) == 0
    assert main(['restore','task',str(target),'not-a-real-snapshot']) == 2
    catalog = ContractCatalog(tmp_path / 'registry')
    a = catalog.register('task', document('tasks/navigation.example.json'))
    assert a['revision'] == '4'
    with pytest.raises((FileExistsError, ValueError)):
        catalog.register('task', document('tasks/navigation.example.json'))


def test_feedback_future_observation_rejected():
    value = document('feedback/event.navigation.example.json')
    value['data']['goal_error']['observed_at'] = '2100-01-01T00:00:00Z'
    report = RelatedDocumentValidator('feedback').check(value)
    assert not report.valid


def test_zone_operation_does_not_grant_transport():
    task = document('tasks/transport.example.json')
    zones = document('semantic_zones/semantic_zones.json')
    zones['zones']['MATERIAL_ZONE_00']['allowed_operations'] = ['inspection']
    report = TaskContractValidator().check(task, zones=zones)
    assert any(x.code == 'TASK.ZONE_OPERATION' for x in report.findings)


def test_completed_feedback_is_not_verified():
    task = document('tasks/navigation.example.json')
    feedback = document('feedback/navigation.example.json')
    result = TaskOutcomeEvaluator().evaluate(task, feedback, execution_id='exec_navigation_001',
                                             started_at='2026-10-29T17:00:00Z',
                                             evaluated_at='2026-10-29T17:03:00Z',
                                             max_feedback_age_s=300)
    assert result['reporting']['status'] == 'COMPLETED'
    assert result['outcome'] == 'REPORTED_COMPLETE_UNVERIFIED'
    assert result['verification']['status'] == 'UNKNOWN'


def test_stale_revision_does_not_complete():
    task = document('tasks/navigation.example.json')
    feedback = document('feedback/navigation.example.json')
    feedback[1]['task_revision'] = 999
    result = TaskOutcomeEvaluator().evaluate(task,feedback,execution_id='exec_navigation_001',
                                             started_at='2026-10-29T17:00:00Z',
                                             evaluated_at='2026-10-29T17:03:00Z',max_feedback_age_s=300)
    assert result['reporting']['status'] == 'INVALID'
    assert result['outcome'] != 'VERIFIED_COMPLETED'


def test_command_identity_freshness_and_duplicates():
    task = document('tasks/navigation.example.json')
    command = document('commands/start.example.json')
    checker = TaskCommandValidator()
    inputs = dict(execution_id='exec_navigation_001',current_state='READY',now='2026-10-29T17:00:10Z',max_age_s=60)
    assert checker.check(command,task,**inputs)['status'] == 'REVIEW_REQUIRED'
    assert checker.check(command,task,**inputs,known_commands=[command])['status'] == 'DUPLICATE'
    assert checker.check(command,task,**{**inputs,'execution_id':'wrong'})['status']=='REJECTED'
    assert checker.check(command,task,**{**inputs,'now':'2026-10-30T17:00:10Z'})['status']=='REJECTED'


def test_transport_rule_needs_positive_delivery_check():
    schema = SchemaRegistry()
    rule = document('verification_rules/transport_verification_rule.json')
    assert not schema.validate_errors(rule,'transport_verification_rule.schema.json')
    rule['delivery']['rules']['payload_at_destination'] = {'enabled':True}
    assert not schema.validate_errors(rule,'transport_verification_rule.schema.json')


def test_inspection_only_reports_verified_with_external_trust():
    task=document('tasks/inspection.example.json')
    profile=document('robot_profiles/husky_01_profile.json')
    capabilities=document('capabilities/husky_01_capabilities.json')
    zones=document('semantic_zones/semantic_zones.json')
    rule=document('verification_rules/inspection_verification_rule.json')
    rules={rule['verification_rule_id']:rule}
    issues=document('issue_policies/issue_policies.example.json')
    feedback=document('feedback/inspection.stage.example.json')
    common=dict(execution_id='exec_inspection_001',started_at='2026-10-29T17:00:00Z',
                evaluated_at='2026-10-29T17:02:00Z',max_feedback_age_s=240,
                profile=profile,capabilities=capabilities,zones=zones,rules=rules,issue_policies=issues,
                verified_zone_presence=frozenset({'MATERIAL_ZONE_W12'}),
                operating_context=document('operating_contexts/husky_01_operating_context.json'),
                verification_policy=document('verification_policies/policy.inspection.example.json'))
    engine=TaskOutcomeEvaluator()
    baseline=engine.evaluate(task,feedback,**common)
    assert baseline['outcome'] == 'REPORTED_COMPLETE_UNVERIFIED'
    feedback=document('feedback/inspection.two_sources.example.json')
    observations=[]
    for i,request in enumerate(task['acquisition']['sensor_requests'] + task['analysis_requests']):
        observations.append(dict(task_id=task['task_id'],task_revision=task['task_revision'],
                                 execution_id='exec_inspection_001',robot_id=task['robot_id'],
                                 phase='completion',check_id='requested_data_present',
                                 evidence_id=f'captured_{i}',provider_id='inspection_record_checker',
                                 method='record_completeness_check',observed_at='2026-10-29T17:01:00Z',
                                 observed=True,checkpoint='inspection:'+request['request_id']))
    finished=engine.evaluate(task,feedback,observations=observations,
                              trusted_evidence_ids=frozenset(x['evidence_id'] for x in observations) |
                              frozenset({'rgb_001', 'depth_001'}),**common)
    assert finished['outcome']=='VERIFIED_COMPLETED'
    assert finished['verification']['status']=='PASS'


def test_stage_goal_error_timestamp_requires_fresh_observation():
    task = document('tasks/navigation.example.json')
    events = document('feedback/navigation.example.json')
    events[1]['data']['goal_error']['observed_at'] = '2026-10-29T17:00:01Z'
    result = TaskOutcomeEvaluator().evaluate(task, events, execution_id='exec_navigation_001',
                                             started_at='2026-10-29T17:00:00Z',
                                             evaluated_at='2026-10-29T17:03:00Z',
                                             max_feedback_age_s=60)
    assert result['reporting']['status'] == 'INVALID'
    assert result['outcome'] != 'VERIFIED_COMPLETED'


def test_event_identity_rejects_conflicting_content_even_with_different_digest(tmp_path):
    catalog = ContractCatalog(tmp_path / 'registry')
    event = document('feedback/event.navigation.example.json')
    catalog.register('feedback', event)
    altered = deepcopy(event)
    altered['message'] = 'conflicting content with the same event_id'
    with pytest.raises(FileExistsError):
        catalog.register('feedback', altered)
