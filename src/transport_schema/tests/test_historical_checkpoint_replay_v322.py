"""Historical verification uses event history, not a new checkpoint contract."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import json

from backbone_contracts.verification.evidence_adapter import EvidenceRecordAdapter
from backbone_contracts.verification.policy_gates import VerificationGateEvaluator
from backbone_contracts.verification.task_outcome import TaskOutcomeEvaluator
from gui.services import guess_kind


EXAMPLES = Path(__file__).resolve().parent.parent / 'examples'
START = '2026-11-03T10:00:00Z'
LATE = '2026-11-03T11:00:00Z'


def doc(path):
    return json.loads((EXAMPLES / path).read_text())


def policy_package():
    task = doc('policy_workflow/transport.task.json')
    policy = doc('policy_workflow/transport.policy.json')
    rule_docs = [doc('policy_workflow/rules/' + name) for name in (
        'transport.rule.json', 'navigation.rule.json')]
    return task, policy, {rule['verification_rule_id']: rule for rule in rule_docs}


def check_history(task, policy):
    from backbone_contracts.validation.verification_policy_validator import VerificationPolicyValidator
    targets = VerificationPolicyValidator._targets(task)
    checks = {}
    observations = []
    checkpoints = {}
    for req in policy['requirements']:
        key = VerificationPolicyValidator._target_key(req)
        checkpoint = targets[key[:-1]][2]
        phase = targets[key[:-1]][1]
        check = key[-1]
        evidence_id = 'proof_' + req['requirement_id']
        captured = '2026-11-03T10:02:00Z'
        verifier = req['required_verifiers'][0]
        observation = {'evidence_id': evidence_id, 'task_id': task['task_id'],
                       'task_revision': task['task_revision'], 'execution_id': 'execution_01',
                       'robot_id': task['robot_id'], 'phase': phase, 'checkpoint': checkpoint,
                       'check_id': check, 'observed_at': captured}
        observation[verifier['type'] == 'human' and 'actor_id' or 'robot_id'] = (
            verifier['actor_id'] if verifier['type'] == 'human' else verifier['robot_id'])
        observations.append(observation)
        checks.setdefault(checkpoint, []).append({'check_id': check, 'status': 'PASS',
                                                  'evidence_ids': [evidence_id]})
        checkpoints[checkpoint] = '2026-11-03T10:02:30Z'
    # Dependent checks must be observed after their prerequisites.
    for obs in observations:
        if obs['check_id'] == 'payload_secured':
            obs['observed_at'] = '2026-11-03T10:03:00Z'
            checkpoints[obs['checkpoint']] = '2026-11-03T10:03:30Z'
    return ([{'checkpoint': key, 'checks': value} for key, value in checks.items()],
            observations, checkpoints)


def test_historical_policy_gate_reconstruction_preserves_freshness_and_trust():
    task, policy, rules = policy_package()
    checks, observations, checkpoints = check_history(task, policy)
    ids = frozenset(item['evidence_id'] for item in observations)
    common = dict(rules=rules, execution_id='execution_01', started_at=START,
                  evaluated_at=LATE, max_age_s=120, observations=observations,
                  trusted_evidence_ids=ids)
    evaluator = VerificationGateEvaluator()
    assert evaluator.evaluate(policy, task, checks, **common)['decision'] == 'BLOCKED'
    replay = evaluator.evaluate(policy, task, checks, checkpoint_times=checkpoints, **common)
    assert replay['decision'] in ('READY', 'READY_WITH_WARNINGS')
    assert all(req['checkpoint_at'] is not None for req in replay['requirements'])
    assert evaluator.evaluate(policy, task, checks, checkpoint_times=checkpoints,
                              **{**common, 'trusted_evidence_ids': frozenset()})['decision'] == 'BLOCKED'
    duplicate = deepcopy(observations)
    duplicate.append(deepcopy(duplicate[0]))
    assert evaluator.evaluate(policy, task, checks, checkpoint_times=checkpoints,
                              **{**common, 'observations': duplicate})['decision'] == 'BLOCKED'


def test_binding_adapter_never_infers_provider_and_checks_identity():
    task = doc('tasks/navigation.example.json')
    record = {'schema_version': '1.1', 'event_id': 'pose_01',
              'task_id': task['task_id'], 'task_revision': task['task_revision'],
              'execution_id': 'exec_navigation_001', 'robot_id': task['robot_id'],
              'event_at': '2026-10-29T17:02:30Z', 'captured_at': '2026-10-29T17:02:29Z',
              'event_type': 'pose',
              'pose': {key: value for key, value in task['goal_pose'].items()
                       if key in ('frame_id', 'position', 'orientation')}}
    binding = {'event_id': 'pose_01', 'phase': 'completion',
               'checkpoint': 'navigation_arrival', 'check_id': 'goal_position',
               'provider_id': 'declared_pose_provider', 'method': 'pose_estimate'}
    adapter = EvidenceRecordAdapter()
    observations, problems = adapter.adapt([record], [binding], task=task,
        execution_id='exec_navigation_001', started_at='2026-10-29T17:00:00Z',
        evaluated_at='2026-10-29T17:03:00Z')
    assert not problems and len(observations) == 1
    assert observations[0]['observed'] == task['goal_pose']['position']
    assert observations[0]['frame_id'] == task['goal_pose']['frame_id']
    assert guess_kind(record) == 'evidence_record'
    assert guess_kind(binding) == 'evidence_binding'
    assert adapter.adapt([record], [], task=task, execution_id='exec_navigation_001',
        started_at='2026-10-29T17:00:00Z', evaluated_at='2026-10-29T17:03:00Z')[0] == []
    bad = deepcopy(record)
    bad['execution_id'] = 'other_execution'
    assert adapter.adapt([bad], [binding], task=task, execution_id='exec_navigation_001',
        started_at='2026-10-29T17:00:00Z', evaluated_at='2026-10-29T17:03:00Z')[1]
    duplicate = adapter.adapt([record, deepcopy(record)], [binding], task=task,
        execution_id='exec_navigation_001', started_at='2026-10-29T17:00:00Z',
        evaluated_at='2026-10-29T17:03:00Z')
    assert not duplicate[0] and duplicate[1]


def test_inspection_old_evidence_remains_valid_at_completed_stage():
    task = doc('tasks/inspection.example.json')
    profile = doc('robot_profiles/husky_01_profile.json')
    caps = doc('capabilities/husky_01_capabilities.json')
    rule = doc('verification_rules/inspection_verification_rule.json')
    feedback = doc('feedback/inspection.two_sources.example.json')
    obs = []
    for i, request in enumerate(task['acquisition']['sensor_requests'] + task['analysis_requests']):
        obs.append({'task_id': task['task_id'], 'task_revision': task['task_revision'],
                    'execution_id': 'exec_inspection_001', 'robot_id': task['robot_id'],
                    'phase': 'completion', 'check_id': 'requested_data_present',
                    'evidence_id': f'captured_{i}', 'provider_id': 'inspection_record_checker',
                    'method': 'record_completeness_check', 'observed_at': '2026-10-29T17:01:00Z',
                    'observed': True, 'checkpoint': 'inspection:' + request['request_id']})
    outcome = TaskOutcomeEvaluator().evaluate(
        task, feedback, execution_id='exec_inspection_001',
        started_at='2026-10-29T17:00:00Z', evaluated_at='2026-10-29T18:00:00Z',
        max_feedback_age_s=240, profile=profile, capabilities=caps,
        zones=doc('semantic_zones/semantic_zones.json'),
        operating_context=doc('operating_contexts/husky_01_operating_context.json'),
        rules={rule['verification_rule_id']: rule},
        issue_policies=doc('issue_policies/issue_policies.example.json'),
        verification_policy=doc('verification_policies/policy.inspection.example.json'),
        verified_zone_presence=frozenset({'MATERIAL_ZONE_W12'}),
        observations=obs, trusted_evidence_ids=frozenset(
            [o['evidence_id'] for o in obs] + ['rgb_001', 'depth_001']))
    assert outcome['outcome'] == 'VERIFIED_COMPLETED'
    assert outcome['reporting']['checkpoint_times']['inspection:inspect_cargo'] < outcome['evaluated_at']
    assert outcome['verification']['rule_sha256']


def test_later_authenticated_retention_failure_does_not_erase_loading_history():
    task, policy, rules = policy_package()
    feedback = doc('feedback/transport.incomplete.example.json')
    unit = task['payload']['load_units'][0]['load_unit_id']
    common = {'task_id': task['task_id'], 'task_revision': task['task_revision'],
              'execution_id': 'exec_transport_001', 'robot_id': task['robot_id'],
              'check_id': 'payload_secured', 'provider_id': 'human_loading_and_handover',
              'method': 'human_attestation'}
    earlier = {**common, 'evidence_id': 'secure_at_loading', 'phase': 'loading',
               'checkpoint': 'loading:' + unit, 'observed_at': '2026-10-29T17:01:59Z',
               'observed': True, 'actor_id': 'operator_01'}
    later = {**common, 'evidence_id': 'loose_at_destination', 'phase': 'delivery',
             'checkpoint': 'delivery:' + unit, 'observed_at': '2026-10-29T17:03:00Z',
             'observed': False, 'actor_id': 'operator_01'}
    outcome = TaskOutcomeEvaluator().evaluate(
        task, feedback, execution_id='exec_transport_001',
        started_at='2026-10-29T17:00:00Z', evaluated_at='2026-10-29T17:30:00Z',
        max_feedback_age_s=120,
        capabilities=doc('capabilities/husky_01_capabilities.json'),
        rules=rules, verification_policy=policy, observations=[earlier, later],
        trusted_evidence_ids=frozenset({'secure_at_loading', 'loose_at_destination'}))
    loading = next(r for r in outcome['verification']['checks'] if
                   r['checkpoint'] == 'loading:' + unit)
    secured = next(c for c in loading['checks'] if c['check_id'] == 'payload_secured')
    assert secured['status'] == 'PASS'
    assert outcome['verification']['later_findings'] == [
        {'evidence_id': 'loose_at_destination', 'check_id': 'payload_secured', 'status': 'FAIL'}]
    assert outcome['outcome'] == 'FAILED'


def test_catalog_execution_history_selects_exact_task_revision_and_run(tmp_path):
    from backbone_contracts.storage.contract_catalog import ContractCatalog
    task = doc('tasks/navigation.example.json')
    feedback = doc('feedback/navigation.example.json')[1]
    record = doc('feedback/navigation.evidence_record.example.json')
    catalog = ContractCatalog(tmp_path / 'history')
    catalog.register('feedback', feedback)
    catalog.register('evidence_record', record)
    history = catalog.execution_history(task['task_id'], task['task_revision'],
                                        'exec_navigation_001', task['robot_id'])
    assert [event['event_id'] for event in history['feedback']] == [feedback['event_id']]
    assert [event['event_id'] for event in history['evidence_records']] == [record['event_id']]
    assert catalog.execution_history(task['task_id'], task['task_revision'],
                                     'other_execution', task['robot_id']) == {
                                         'feedback': [], 'evidence_records': []}
    binding = doc('feedback/navigation.evidence_binding.example.json')
    result = TaskOutcomeEvaluator().evaluate_from_catalog(
        task, catalog, execution_id='exec_navigation_001',
        started_at='2026-10-29T17:00:00Z', evaluated_at='2026-10-29T18:00:00Z',
        max_feedback_age_s=120, evidence_bindings=[binding])
    assert result['verification']['adapted_evidence_count'] == 1
    assert result['outcome'] != 'VERIFIED_COMPLETED'  # No authenticated trust.
