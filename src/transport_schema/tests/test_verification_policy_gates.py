"""Policy-gated transport: no acceptance from untrusted or downgraded evidence."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import json

import pytest

from backbone_contracts.schema_registry import SchemaRegistry
from backbone_contracts.validation.verification_policy_validator import VerificationPolicyValidator
from backbone_contracts.validation.task_contract_validator import TaskContractValidator
from backbone_contracts.verification.policy_gates import VerificationGateEvaluator
from backbone_contracts.verification.task_outcome import TaskOutcomeEvaluator

EXAMPLES = Path(__file__).resolve().parent.parent / 'examples'
START = '2026-11-03T10:00:00Z'
NOW = '2026-11-03T10:05:00Z'


def doc(path):
    return json.loads((EXAMPLES / path).read_text())


@pytest.fixture
def package():
    task = doc('policy_workflow/transport.task.json')
    policy = doc('policy_workflow/transport.policy.json')
    sources = [doc('policy_workflow/rules/' + name) for name in (
        'transport.rule.json', 'navigation.rule.json')]
    return task, policy, {r['verification_rule_id']: r for r in sources}


def measures(task, policy, statuses=None):
    statuses = statuses or {}
    target_index = VerificationPolicyValidator._targets(task)
    grouped = {}
    observations = []
    for req in policy['requirements']:
        key = VerificationPolicyValidator._target_key(req)
        checkpoint = target_index[key[:-1]][2]
        check_id = key[-1]
        rid = req['requirement_id']
        status = statuses.get(rid, 'PASS')
        evidence_id = 'evidence_' + rid
        timestamp = ('2026-11-03T10:02:00Z' if rid == 'loading_secured'
                     else '2026-11-03T10:01:00Z')
        verifier = req['required_verifiers'][0]
        observation = {'evidence_id': evidence_id, 'task_id': task['task_id'],
                       'task_revision': task['task_revision'], 'execution_id': 'execution_01',
                       'robot_id': task['robot_id'], 'phase': target_index[key[:-1]][1],
                       'check_id': check_id,
                       'observed_at': timestamp, 'checkpoint': checkpoint}
        if verifier['type'] == 'human':
            observation['actor_id'] = verifier['actor_id']
        observations.append(observation)
        grouped.setdefault(checkpoint, []).append({'check_id': check_id, 'status': status,
                                                    'evidence_ids': [evidence_id] if status != 'UNKNOWN' else []})
    checks = [{'checkpoint': k, 'checks': v} for k, v in grouped.items()]
    return checks, observations


def evaluate(task, policy, rules, statuses=None, *, trusted=True, reviews=(),
             trusted_review_ids=frozenset(), authorized_review_actors=frozenset()):
    checks, observations = measures(task, policy, statuses)
    return VerificationGateEvaluator().evaluate(
        policy, task, checks, rules=rules, execution_id='execution_01', max_age_s=300,
        started_at=START, evaluated_at=NOW, observations=observations,
        trusted_evidence_ids=frozenset(o['evidence_id'] for o in observations) if trusted else frozenset(),
        reviews=reviews, trusted_review_ids=trusted_review_ids,
        authorized_review_actors=authorized_review_actors)


def test_examples_and_reference_coverage(package):
    task, policy, rules = package
    schemas = SchemaRegistry()
    assert not schemas.validate_errors(task, 'task.schema.json')
    assert not schemas.validate_errors(policy, 'verification_policy.schema.json')
    assert VerificationPolicyValidator().check(policy, task, rules=rules).decision == 'VALID'


def test_required_gate_decisions_and_assessments(package):
    task, policy, rules = package
    assert evaluate(task, policy, rules)['decision'] == 'READY'
    cosmetic = evaluate(task, policy, rules, {'loading_cosmetic': 'FAIL'})
    assert cosmetic['decision'] == 'READY_WITH_WARNINGS'
    assert next(r for r in cosmetic['requirements'] if r['requirement_id'] == 'loading_cosmetic')['assessment'] == 'FAIL'
    uncertain = evaluate(task, policy, rules, {'loading_type': 'UNKNOWN'})
    assert uncertain['decision'] == 'REVIEW_REQUIRED'
    blocked = evaluate(task, policy, rules, {'loading_secured': 'UNKNOWN'})
    assert blocked['decision'] == 'BLOCKED'
    assert next(g for g in blocked['gates'] if g['gate'] == 'loaded_travel')['decision'] == 'BLOCKED'
    assert evaluate(task, policy, rules, {'delivery_payload': 'FAIL'})['decision'] == 'BLOCKED'
    assert evaluate(task, policy, rules, {'loading_cosmetic': 'UNKNOWN'})['decision'] == 'READY_WITH_WARNINGS'


def test_untrusted_and_unmatched_verifiers_never_pass(package):
    task, policy, rules = package
    assert evaluate(task, policy, rules, trusted=False)['decision'] == 'BLOCKED'
    altered = deepcopy(policy)
    next(r for r in altered['requirements'] if r['requirement_id'] == 'delivery_payload')[
        'required_verifiers'][0]['robot_id'] = 'unregistered_robot'
    assert evaluate(task, altered, rules)['decision'] == 'BLOCKED'


def test_stale_or_cross_execution_evidence_cannot_satisfy_gates(package):
    task, policy, rules = package
    checks, observations = measures(task, policy)
    observations[0]['execution_id'] = 'different_execution'
    gate = VerificationGateEvaluator().evaluate(
        policy, task, checks, rules=rules, execution_id='execution_01', max_age_s=300,
        started_at=START, evaluated_at=NOW, observations=observations,
        trusted_evidence_ids=frozenset(o['evidence_id'] for o in observations))
    assert gate['decision'] == 'BLOCKED'
    checks, observations = measures(task, policy)
    with pytest.raises(ValueError, match='freshness'):
        VerificationGateEvaluator().evaluate(
            policy, task, checks, rules=rules, execution_id='execution_01', max_age_s=float('inf'),
            started_at=START, evaluated_at=NOW, observations=observations)
    expired = VerificationGateEvaluator().evaluate(
        policy, task, checks, rules=rules, execution_id='execution_01', max_age_s=30,
        started_at=START, evaluated_at=NOW, observations=observations,
        trusted_evidence_ids=frozenset(o['evidence_id'] for o in observations))
    assert expired['decision'] == 'BLOCKED'


def test_ordering_is_required_for_dependent_checks(package):
    task, policy, rules = package
    checks, observations = measures(task, policy)
    for obs in observations:
        if obs['evidence_id'] == 'evidence_loading_secured':
            obs['observed_at'] = START
    output = VerificationGateEvaluator().evaluate(
        policy, task, checks, rules=rules, execution_id='execution_01', max_age_s=300,
        started_at=START, evaluated_at=NOW, observations=observations,
        trusted_evidence_ids=frozenset(o['evidence_id'] for o in observations))
    assert next(g for g in output['gates'] if g['gate'] == 'loaded_travel')['decision'] == 'BLOCKED'
    secured = next(r for r in output['requirements'] if r['requirement_id'] == 'loading_secured')
    assert secured['assessment'] == 'PASS' and not secured['accepted']


def test_reviews_require_external_authority_and_cannot_override_identity(package):
    task, policy, rules = package
    accepted = {'schema_version': '1.0', 'review_id': 'review_001', 'task_id': task['task_id'],
                'task_revision': task['task_revision'], 'execution_id': 'execution_01',
                'policy_id': policy['policy_id'], 'policy_revision': policy['policy_revision'],
                'requirement_id': 'loading_type', 'actor_id': 'supervisor_01',
                'reviewed_at': '2026-11-03T10:03:00Z', 'decision': 'ACCEPTED',
                'reason': 'Review requested'}
    common = dict(reviews=[accepted], trusted_review_ids=frozenset({'review_001'}),
                  authorized_review_actors=frozenset({'supervisor_01'}))
    unresolved = evaluate(task, policy, rules, {'loading_type': 'UNKNOWN'}, **common)
    assert unresolved['decision'] == 'REVIEW_REQUIRED'
    changed = deepcopy(policy)
    next(r for r in changed['requirements'] if r['requirement_id'] == 'loading_cosmetic')[
        'handling']['level'] = 'review_required'
    accepted['requirement_id'] = 'loading_cosmetic'
    assert evaluate(task, changed, rules, {'loading_cosmetic': 'FAIL'})['decision'] == 'REVIEW_REQUIRED'
    reviewed = evaluate(task, changed, rules, {'loading_cosmetic': 'FAIL'}, **common)
    assert reviewed['decision'] == 'READY_WITH_WARNINGS'
    assertion = next(r for r in reviewed['requirements'] if r['requirement_id'] == 'loading_cosmetic')
    assert assertion['assessment'] == 'FAIL' and assertion['review_id'] == 'review_001'
    assert evaluate(task, changed, rules, {'loading_cosmetic': 'FAIL'},
                    reviews=[accepted])['decision'] == 'REVIEW_REQUIRED'


def test_policy_cannot_downgrade_safety_or_omit_check(package):
    task, policy, rules = package
    checker = VerificationPolicyValidator()
    for requirement in ('loading_secured', 'loading_type', 'delivery_payload'):
        altered = deepcopy(policy)
        next(r for r in altered['requirements'] if r['requirement_id'] == requirement)[
            'handling']['level'] = 'advisory'
        assert not checker.check(altered, task, rules=rules).valid
    altered = deepcopy(policy)
    altered['requirements'] = [r for r in altered['requirements'] if r['requirement_id'] != 'delivery_handover']
    assert not checker.check(altered, task, rules=rules).valid
    altered = deepcopy(policy)
    next(r for r in altered['requirements'] if r['requirement_id'] == 'loading_quantity')[
        'depends_on'] = ['loading_secured']
    assert not checker.check(altered, task, rules=rules).valid
    disabled = deepcopy(rules)
    transport_rule = disabled['material_brick_example'] = deepcopy(disabled['material_brick_example'])
    transport_rule['loading']['rules']['payload_secured']['enabled'] = False
    assert not checker.check(policy, task, rules=disabled).valid


def test_removed_flag_and_old_contracts_rejected(package):
    task, policy, rules = package
    altered = deepcopy(policy)
    altered['gates'][0]['allow_advisory_warnings'] = True
    assert SchemaRegistry().validate_errors(altered, 'verification_policy.schema.json')
    assert SchemaRegistry().validate_errors({**task, 'schema_version': '1.6'}, 'task.schema.json')
    assert SchemaRegistry().validate_errors({**policy, 'schema_version': '1.2'}, 'verification_policy.schema.json')
    no_policy = deepcopy(task)
    no_policy.pop('verification_policy_ref')
    assert SchemaRegistry().validate_errors(no_policy, 'task.schema.json')
    assert not VerificationPolicyValidator().check(policy, no_policy, rules=rules).valid


def test_task_outcome_exposes_policy_without_fabricating_passes(package):
    task, policy, rules = package
    result = TaskOutcomeEvaluator().evaluate(
        task, [], execution_id='execution_01', started_at=START,
        evaluated_at=NOW, max_feedback_age_s=60, rules=rules, verification_policy=policy)
    assert result['verification']['gates']['decision'] == 'BLOCKED'
    assert result['outcome'] != 'VERIFIED_COMPLETED'
    assert result['runtime_admission'] == 'NOT_ASSESSED'


def test_policy_rejects_invalid_task_and_mismatched_rule_documents(package):
    task, policy, rules = package
    invalid_task = deepcopy(task)
    invalid_task['payload']['load_units'][0]['load_unit_id'] = None
    assert not VerificationPolicyValidator().check(policy, invalid_task, rules=rules).valid
    wrong_type = deepcopy(rules)
    transport_id = next(r['verification_rule_id'] for r in rules.values()
                        if r['task_type'] == 'transport')
    wrong_type[transport_id] = deepcopy(wrong_type[transport_id])
    wrong_type[transport_id]['task_type'] = 'inspection'
    assert not VerificationPolicyValidator().check(policy, task, rules=wrong_type).valid
    wrong_identity = deepcopy(rules)
    wrong_identity[transport_id] = deepcopy(wrong_identity[transport_id])
    wrong_identity[transport_id]['verification_rule_id'] = 'another_rule'
    assert not VerificationPolicyValidator().check(policy, task, rules=wrong_identity).valid


def test_policy_rejects_duplicate_transport_unit_identity(package):
    task, policy, rules = package
    invalid_task = deepcopy(task)
    invalid_task['payload']['load_units'].append(deepcopy(task['payload']['load_units'][0]))
    assert any(f.code == 'POLICY.DUPLICATE_LOAD_UNIT' for f in
               VerificationPolicyValidator().check(policy, invalid_task, rules=rules).findings)
    assert any(f.code == 'TASK.DUPLICATE_LOAD_UNIT' for f in
               TaskContractValidator().check(invalid_task).findings)


def test_duplicate_review_id_never_authorizes_a_requirement(package):
    task, policy, rules = package
    changed = deepcopy(policy)
    next(r for r in changed['requirements'] if r['requirement_id'] == 'loading_cosmetic')[
        'handling']['level'] = 'review_required'
    review = {'schema_version': '1.0', 'review_id': 'review_duplicate',
              'task_id': task['task_id'], 'task_revision': task['task_revision'],
              'execution_id': 'execution_01', 'policy_id': changed['policy_id'],
              'policy_revision': changed['policy_revision'], 'requirement_id': 'loading_cosmetic',
              'actor_id': 'supervisor_01', 'reviewed_at': '2026-11-03T10:03:00Z',
              'decision': 'ACCEPTED', 'reason': 'External inspection'}
    conflicting = {**review, 'requirement_id': 'loading_type'}
    output = evaluate(task, changed, rules, {'loading_cosmetic': 'FAIL'},
                      reviews=[review, conflicting],
                      trusted_review_ids=frozenset({'review_duplicate'}),
                      authorized_review_actors=frozenset({'supervisor_01'}))
    item = next(r for r in output['requirements'] if r['requirement_id'] == 'loading_cosmetic')
    assert not item['accepted'] and item['review_id'] is None
    assert output['decision'] == 'REVIEW_REQUIRED'


def test_review_must_follow_the_evidence_it_reviews(package):
    task, policy, rules = package
    changed = deepcopy(policy)
    next(r for r in changed['requirements'] if r['requirement_id'] == 'loading_cosmetic')[
        'handling']['level'] = 'review_required'
    review = {'schema_version': '1.0', 'review_id': 'review_too_early',
              'task_id': task['task_id'], 'task_revision': task['task_revision'],
              'execution_id': 'execution_01', 'policy_id': changed['policy_id'],
              'policy_revision': changed['policy_revision'], 'requirement_id': 'loading_cosmetic',
              'actor_id': 'supervisor_01', 'reviewed_at': '2026-11-03T10:00:30Z',
              'decision': 'ACCEPTED', 'reason': 'Earlier inspection'}
    output = evaluate(task, changed, rules, {'loading_cosmetic': 'FAIL'}, reviews=[review],
                      trusted_review_ids=frozenset({'review_too_early'}),
                      authorized_review_actors=frozenset({'supervisor_01'}))
    assert output['decision'] == 'REVIEW_REQUIRED'


def test_phase_and_robot_provenance_must_match(package):
    task, policy, rules = package
    checks, observations = measures(task, policy)
    observations[0]['phase'] = 'delivery' if observations[0]['phase'] == 'loading' else 'loading'
    output = VerificationGateEvaluator().evaluate(
        policy, task, checks, rules=rules, execution_id='execution_01', max_age_s=300,
        started_at=START, evaluated_at=NOW, observations=observations,
        trusted_evidence_ids=frozenset(o['evidence_id'] for o in observations))
    assert output['decision'] == 'BLOCKED'
    checks, observations = measures(task, policy)
    observations[0]['robot_id'] = 'another_robot'
    output = VerificationGateEvaluator().evaluate(
        policy, task, checks, rules=rules, execution_id='execution_01', max_age_s=300,
        started_at=START, evaluated_at=NOW, observations=observations,
        trusted_evidence_ids=frozenset(o['evidence_id'] for o in observations))
    assert output['decision'] == 'BLOCKED'


def test_out_of_execution_receipt_is_never_accepted(package):
    task, policy, rules = package
    unit = task['payload']['load_units'][0]
    old_receipt = {'evidence_id': 'old_receipt', 'task_id': task['task_id'],
                   'task_revision': task['task_revision'], 'execution_id': 'execution_01',
                   'robot_id': task['robot_id'], 'phase': 'delivery',
                   'check_id': 'payload_at_destination',
                   'checkpoint': 'delivery:' + unit['load_unit_id'],
                   'observed_at': '2026-11-03T09:59:00Z', 'actor_id': 'operator_01',
                   'observed': {'payload_id': task['payload']['payload_id'],
                                'destination_ref': task['destination']['zone_ref'],
                                'verified_at_destination': True}}
    result = TaskOutcomeEvaluator().evaluate(
        task, [], execution_id='execution_01', started_at=START, evaluated_at=NOW,
        max_feedback_age_s=600, rules=rules, verification_policy=policy,
        observations=[old_receipt], trusted_evidence_ids=frozenset({'old_receipt'}),
        authorized_receipt_actors=frozenset({'operator_01'}))
    assert any('Missing trusted destination receipt' in p for p in result['verification']['problems'])
    with pytest.raises(ValueError, match='Observation records must be mappings'):
        TaskOutcomeEvaluator().evaluate(
            task, [], execution_id='execution_01', started_at=START,
            evaluated_at=NOW, max_feedback_age_s=600, rules=rules,
            verification_policy=policy, observations=['malformed_observation'])


def test_declared_identity_color_cannot_be_waived_by_a_review(package):
    task, policy, rules = package
    changed = deepcopy(policy)
    changed_rules = deepcopy(rules)
    unit = task['payload']['load_units'][0]
    rule_id = unit['verification_rule_id']
    changed_rules[rule_id]['loading']['rules']['color'] = {'enabled': True}
    changed['requirements'].append({
        'requirement_id': 'loading_color',
        'target': {'kind': 'load_unit', 'load_unit_id': unit['load_unit_id'],
                   'phase': 'loading', 'check_id': 'color'},
        'checkpoint': 'after_loading', 'depends_on': [],
        'required_verifiers': [{'type': 'human', 'actor_id': 'operator_01'}],
        'handling': {'level': 'review_required'}})
    next(g for g in changed['gates'] if g['gate'] == 'loaded_travel')[
        'requirements'].append('loading_color')
    review = {'schema_version': '1.0', 'review_id': 'color_review',
              'task_id': task['task_id'], 'task_revision': task['task_revision'],
              'execution_id': 'execution_01', 'policy_id': changed['policy_id'],
              'policy_revision': changed['policy_revision'], 'requirement_id': 'loading_color',
              'actor_id': 'supervisor_01', 'reviewed_at': '2026-11-03T10:03:00Z',
              'decision': 'ACCEPTED', 'reason': 'Color review'}
    output = evaluate(task, changed, changed_rules, {'loading_color': 'FAIL'},
                      reviews=[review], trusted_review_ids=frozenset({'color_review'}),
                      authorized_review_actors=frozenset({'supervisor_01'}))
    color = next(r for r in output['requirements'] if r['requirement_id'] == 'loading_color')
    assert color['assessment'] == 'FAIL' and not color['accepted']
    assert output['decision'] == 'REVIEW_REQUIRED'


def test_newer_authenticated_rejection_invalidates_previous_review(package):
    task, policy, rules = package
    changed = deepcopy(policy)
    next(r for r in changed['requirements'] if r['requirement_id'] == 'loading_cosmetic')[
        'handling']['level'] = 'review_required'
    review = {'schema_version': '1.0', 'review_id': 'review_accepted',
              'task_id': task['task_id'], 'task_revision': task['task_revision'],
              'execution_id': 'execution_01', 'policy_id': changed['policy_id'],
              'policy_revision': changed['policy_revision'], 'requirement_id': 'loading_cosmetic',
              'actor_id': 'supervisor_01', 'reviewed_at': '2026-11-03T10:02:00Z',
              'decision': 'ACCEPTED', 'reason': 'Initial review'}
    rejected = {**review, 'review_id': 'review_rejected',
                'reviewed_at': '2026-11-03T10:04:00Z', 'decision': 'REJECTED',
                'reason': 'Evidence contradicts initial review'}
    output = evaluate(task, changed, rules, {'loading_cosmetic': 'FAIL'},
                      reviews=[review, rejected],
                      trusted_review_ids=frozenset({'review_accepted', 'review_rejected'}),
                      authorized_review_actors=frozenset({'supervisor_01'}))
    assert output['decision'] == 'REVIEW_REQUIRED'
