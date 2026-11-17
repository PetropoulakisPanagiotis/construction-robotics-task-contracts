"""Inspection processing uses independently timestamped captures and untrusted results."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pytest

from backbone_contracts.models.feedback import TaskFeedback
from backbone_contracts.schema_registry import SchemaRegistry
from backbone_contracts.validation.inspection_feedback_links import inspection_feedback_problems
from backbone_contracts.validation.profile_checks import cross_check
from backbone_contracts.validation.task_contract_validator import TaskContractValidator
from backbone_contracts.validation.verification_policy_validator import VerificationPolicyValidator
from backbone_contracts.verification.task_outcome import TaskOutcomeEvaluator
from gui.services import validate_workspace


ROOT = Path(__file__).resolve().parents[1] / 'examples'


def example(name):
    return json.loads((ROOT / name).read_text())


@pytest.fixture
def docs():
    return (example('tasks/inspection.example.json'),
            example('capabilities/husky_01_capabilities.json'),
            example('robot_profiles/husky_01_profile.json'),
            example('feedback/inspection.two_sources.example.json'))


def test_declared_sensor_and_processing_sources(docs):
    task, capabilities, profile, feedback = docs
    sources = capabilities['capability_profiles']['inspection']['data_sources']
    assert not cross_check(profile, capabilities)
    assert sources[-2]['source_type'] == 'processing'
    assert sources[-2]['sensor_refs'] == ['payload_camera']
    assert sources[-2]['input_types'] == ['rgb', 'depth']
    assert not inspection_feedback_problems(task, feedback, capabilities=capabilities)


def test_old_sensor_only_declaration_not_accepted(docs):
    _, capabilities, _, _ = docs
    capabilities['capability_profiles']['inspection']['data_sources'][0] = {
        'sensor_ref': 'payload_camera', 'data_types': ['rgb']}
    assert SchemaRegistry().validate_errors(capabilities, 'capabilities.schema.json')


def test_multiple_sensor_inputs_supported(docs):
    task, capabilities, profile, feedback = deepcopy(docs)
    source = capabilities['capability_profiles']['inspection']['data_sources'][-2]
    source['sensor_refs'] = ['payload_camera', 'wrist_camera']
    source['input_types'] = ['rgb', 'depth']
    assert not cross_check(profile, capabilities)
    extra = deepcopy(feedback[0])
    extra['event_id'] = 'wrist_record_01'
    extra['data']['evidence_id'] = 'wrist_rgb_001'
    extra['data']['sensor_ref'] = 'wrist_camera'
    feedback.insert(2, extra)
    feedback[3]['data']['input_evidence_refs'].append('wrist_rgb_001')
    assert not inspection_feedback_problems(task, feedback, capabilities=capabilities)
    feedback.pop(2)
    assert any('Incorrect sensor inputs' in problem for problem in
               inspection_feedback_problems(task, feedback, capabilities=capabilities))


def test_processing_request_without_explicit_snapshot_is_schema_valid(docs):
    task, *_ = docs
    task['acquisition'].pop('sensor_requests')
    assert not SchemaRegistry().validate_errors(task, 'task.schema.json')
    task.pop('analysis_requests')
    assert SchemaRegistry().validate_errors(task, 'task.schema.json')


def test_duplicate_request_ids_cross_sensor_processing_rejected(docs):
    task, *_ = docs
    task['analysis_requests'][0]['request_id'] = task['acquisition']['sensor_requests'][0]['request_id']
    report = TaskContractValidator().check(task)
    assert any(f.code == 'TASK.DUPLICATE_INSPECTION_REQUEST' for f in report.findings)


def test_unknown_processing_source_rejected(docs):
    task, capabilities, profile, _ = docs
    task['analysis_requests'][0]['source_ref'] = 'not_installed'
    report = TaskContractValidator().check(task, capabilities=capabilities, profile=profile)
    assert any(f.code == 'TASK.INSPECTION_PROCESSING_SOURCE' for f in report.findings)


def test_wrong_modality_and_unknown_sensor_rejected(docs):
    _, capabilities, profile, _ = docs
    source = capabilities['capability_profiles']['inspection']['data_sources'][-2]
    source['sensor_refs'] = ['primary_lidar']
    assert any('incompatible sensor modalities' in issue for issue in cross_check(profile, capabilities))
    source['sensor_refs'] = ['nonexistent_camera']
    assert any('unknown sensor' in issue for issue in cross_check(profile, capabilities))


def test_policy_must_cover_processing_request(docs):
    task, *_ = docs
    rule = example('verification_rules/inspection_verification_rule.json')
    rules = {rule['verification_rule_id']: rule}
    policy = example('verification_policies/policy.inspection.example.json')
    assert VerificationPolicyValidator().check(policy, task, rules=rules).valid
    policy['requirements'].pop()
    policy['gates'][0]['requirements'].pop()
    assert any(f.code == 'POLICY.COVERAGE' for f in
               VerificationPolicyValidator().check(policy, task, rules=rules).findings)


def test_typed_outputs_and_processing_timestamp(docs):
    *_, feedback = docs
    analysis = feedback[2]
    assert not SchemaRegistry().validate_errors(analysis, 'feedback.schema.json')
    assert TaskFeedback(analysis).check_local().valid
    bad = deepcopy(analysis)
    bad['data']['outputs'][0]['data_type'] = 'unknown'
    assert SchemaRegistry().validate_errors(bad, 'feedback.schema.json')
    bad = deepcopy(analysis)
    bad['data']['produced_at'] = '2026-10-29T17:03:00Z'
    assert not TaskFeedback(bad).check_local().valid


@pytest.mark.parametrize('alteration,expected', [
    ('missing', 'Missing execution-linked sensor capture'),
    ('future', 'Input captured after inference'),
    ('cross_execution', 'Cross-execution sensor input'),
    ('duplicate', 'Duplicate sensor evidence ID'),
    ('wrong_output', 'Undeclared output type'),
    ('wrong_modality', 'Missing required input modalities'),
])
def test_bad_processing_input_claims_are_rejected(docs, alteration, expected):
    task, capabilities, _, feedback = deepcopy(docs)
    if alteration == 'missing':
        feedback.pop(1)
    elif alteration == 'future':
        feedback[1]['data']['observed_at'] = '2026-10-29T17:01:30Z'
    elif alteration == 'cross_execution':
        feedback[1]['execution_id'] = 'different_run'
    elif alteration == 'duplicate':
        feedback[1]['data']['evidence_id'] = 'rgb_001'
    elif alteration == 'wrong_output':
        feedback[2]['data']['outputs'][0]['data_type'] = 'point_cloud'
    elif alteration == 'wrong_modality':
        feedback[1]['data']['data_type'] = 'rgb'
    assert any(expected in issue for issue in
               inspection_feedback_problems(task, feedback, capabilities=capabilities))


def test_missing_processing_result_does_not_verify_task(docs):
    task, _, _, feedback = docs
    outcome = TaskOutcomeEvaluator().evaluate(
        task, feedback[:2] + feedback[3:], execution_id='exec_inspection_001',
        started_at='2026-10-29T17:00:00Z', evaluated_at='2026-10-29T17:02:00Z',
        max_feedback_age_s=240)
    assert outcome['outcome'] != 'VERIFIED_COMPLETED'
    assert 'Missing processing result for inspect_cargo' in outcome['verification']['problems']


def test_untrusted_vlm_answer_never_verifies_task(docs):
    task, _, _, feedback = docs
    outcome = TaskOutcomeEvaluator().evaluate(
        task, feedback, execution_id='exec_inspection_001',
        started_at='2026-10-29T17:00:00Z', evaluated_at='2026-10-29T17:02:00Z',
        max_feedback_age_s=240)
    assert outcome['outcome'] != 'VERIFIED_COMPLETED'
    assert outcome['verification']['status'] == 'UNKNOWN'


def test_gui_reports_missing_processing_input(docs):
    task, capabilities, _, feedback = docs
    # Feedback remains invalid for cross-document input provenance without the depth capture.
    entries = [task, capabilities, feedback[0], feedback[2]]
    files = [{'id':str(i),'path':f'test_{i}.json','kind':kind,'text':json.dumps(value)}
             for i,(kind,value) in enumerate(zip(
                 ['task','capabilities','feedback','feedback'], entries))]
    result = validate_workspace(files)
    assert 'GUI.INSPECTION_INPUT' in str(result)


def test_analysis_only_task_command_and_examples(docs):
    from backbone_contracts.validation.task_command_validator import TaskCommandValidator
    task = example('tasks/inspection.vlm_only.example.json')
    policy = example('verification_policies/policy.inspection.vlm_only.example.json')
    command = example('commands/start.inspection_vlm.example.json')
    feedback = example('feedback/inspection.vlm_only.example.json')
    rule = example('verification_rules/inspection_verification_rule.json')
    assert not SchemaRegistry().validate_errors(command, 'command.schema.json')
    assert VerificationPolicyValidator().check(
        policy, task, rules={rule['verification_rule_id']: rule}).valid
    assert not inspection_feedback_problems(task, feedback, capabilities=docs[1])
    outcome = TaskCommandValidator().check(
        command, task, execution_id=command['execution_id'],
        current_state='READY', now='2026-10-29T17:00:01Z', max_age_s=60)
    assert outcome['status'] != 'REJECTED'


def test_stale_input_and_bad_sensor_outputs(docs):
    task, capabilities, _, feedback = deepcopy(docs)
    assert any('Stale input for inference' in finding for finding in
               inspection_feedback_problems(task, feedback, capabilities=capabilities,
                                            max_input_age_s=1))
    capabilities['capability_profiles']['inspection']['data_sources'][0]['output_types'] = ['string']
    assert SchemaRegistry().validate_errors(capabilities, 'capabilities.schema.json')


def test_duplicate_inspection_source_ids_rejected_without_profile(docs):
    from backbone_contracts.models.capabilities import RobotCapabilities
    _, capabilities, _, _ = deepcopy(docs)
    sources = capabilities['capability_profiles']['inspection']['data_sources']
    sources[-1]['source_id'] = sources[-2]['source_id']
    report = RobotCapabilities(capabilities).check_local()
    assert any(item.code == 'CAPABILITY.INSPECTION_SOURCE_ID' for item in report.findings)
