"""Regression coverage for replayed evidence identities and strict scalar types."""
from datetime import datetime, timezone

from backbone_contracts.verification.evidence import verify_phase


def test_boolean_cannot_satisfy_integer_payload_quantity():
    rule = {'task_type': 'transport', 'loading': {
        'rules': {'payload_quantity': {'enabled': True}}}}
    capabilities = {'capability_profiles': {'material_transport': {
        'verification_support': {'evidence_providers': [{
            'provider_id': 'quantity_reader', 'method': 'manual',
            'supported_checks': ['payload_quantity']}]}}}}
    evidence = {'task_id': 'task_1', 'task_revision': 1,
                'execution_id': 'run_1', 'robot_id': 'husky_1',
                'phase': 'loading', 'check_id': 'payload_quantity',
                'provider_id': 'quantity_reader', 'method': 'manual',
                'evidence_id': 'e_1', 'observed_at': '2026-11-04T10:00:00Z',
                'observed': True}
    params = dict(rule=rule, capabilities=capabilities, phase='loading',
                  task_id='task_1', task_revision=1, execution_id='run_1',
                  robot_id='husky_1', expected={'payload_quantity': 1},
                  now=datetime(2026, 11, 4, 10, 0, tzinfo=timezone.utc),
                  max_age_s=5, trusted_evidence_ids=frozenset({'e_1'}))
    assert verify_phase(observations=[evidence], **params).checks[0].status == 'UNKNOWN'
    evidence['observed'] = 1
    assert verify_phase(observations=[evidence], **params).checks[0].status == 'PASS'
    assert verify_phase(observations=[evidence, dict(evidence)], **params).checks[0].status == 'UNKNOWN'
