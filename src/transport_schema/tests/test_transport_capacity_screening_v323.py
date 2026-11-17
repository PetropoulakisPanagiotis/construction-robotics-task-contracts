"""Static transport load-capacity checks use declared values, not runtime admission."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import json

import pytest

from backbone_contracts.cli import main
from backbone_contracts.validation.task_contract_validator import TaskContractValidator


DEMO = Path(__file__).resolve().parent.parent / 'demo' / 'screening'


def fixture(name: str) -> dict:
    return json.loads((DEMO / name).read_text(encoding='utf-8'))


def inputs() -> tuple[dict, dict]:
    return (fixture('transport.capacity_exceeded.fixture.json'),
            fixture('robot_profile.capacity.fixture.json'))


@pytest.mark.parametrize(('mass', 'limit', 'expected_code', 'decision'), [
    (30.0, 20.0, 'TASK.PAYLOAD_CAPACITY_EXCEEDED', 'REJECTED'),
    (20.0, 20.0, None, 'REVIEW_REQUIRED'),
    (15.0, 20.0, None, 'REVIEW_REQUIRED'),
    (30.0, None, 'TASK.PAYLOAD_LIMIT_UNKNOWN', 'REVIEW_REQUIRED'),
    (None, 20.0, 'TASK.PAYLOAD_MASS', 'REVIEW_REQUIRED'),
    (None, None, 'TASK.PAYLOAD_MASS', 'REVIEW_REQUIRED'),
])
def test_transport_mass_limit_cases(mass, limit, expected_code, decision):
    task, profile = inputs()
    task['payload']['total_mass_kg'] = mass
    profile['attachments'][task['payload']['carrier_ref']]['carrier_properties']['payload_limits']['max_total_payload_mass_kg'] = limit
    report = TaskContractValidator().check(task, profile=profile)
    codes = {finding.code for finding in report.findings}
    assert report.decision == decision
    assert ('TASK.PAYLOAD_CAPACITY_EXCEEDED' in codes) == (mass is not None and limit is not None and mass > limit)
    if expected_code:
        assert expected_code in codes
    if mass is None and limit is None:
        assert 'TASK.PAYLOAD_LIMIT_UNKNOWN' in codes
    if mass is not None and limit is not None and mass <= limit:
        assert 'TASK.PAYLOAD_MASS' not in codes
        assert 'TASK.PAYLOAD_LIMIT_UNKNOWN' not in codes


def test_missing_carrier_and_missing_profile_do_not_invent_capacity():
    task, profile = inputs()
    unknown_carrier = deepcopy(task)
    unknown_carrier['payload']['carrier_ref'] = 'unregistered_carrier'
    report = TaskContractValidator().check(unknown_carrier, profile=profile)
    codes = {finding.code for finding in report.findings}
    assert 'TASK.CARRIER_UNKNOWN' in codes
    assert 'TASK.PAYLOAD_CAPACITY_EXCEEDED' not in codes
    assert 'TASK.PAYLOAD_LIMIT_UNKNOWN' not in codes
    missing_profile = TaskContractValidator().check(task)
    codes = {finding.code for finding in missing_profile.findings}
    assert 'TASK.PROFILE_REQUIRED' in codes
    assert 'TASK.PAYLOAD_CAPACITY_EXCEEDED' not in codes


def test_source_inputs_are_not_modified_and_finding_is_diagnostic():
    task, profile = inputs()
    original_task, original_profile = deepcopy(task), deepcopy(profile)
    report = TaskContractValidator().check(task, profile=profile)
    finding = next(f for f in report.findings if f.code == 'TASK.PAYLOAD_CAPACITY_EXCEEDED')
    assert finding.stage == 'consistency'
    assert finding.blocking
    assert '30.0 kg' in finding.message and '20.0 kg' in finding.message
    assert task == original_task and profile == original_profile


def test_cli_check_task_exposes_existing_validation_finding(capsys):
    task = DEMO / 'transport.capacity_exceeded.fixture.json'
    profile = DEMO / 'robot_profile.capacity.fixture.json'
    result = main(['check-task', str(task), '--profile', str(profile)])
    response = json.loads(capsys.readouterr().out)
    assert result == 2
    assert response['decision'] == 'REJECTED'
    assert response['runtime_admission'] == 'NOT_ASSESSED'
    assert any(f['code'] == 'TASK.PAYLOAD_CAPACITY_EXCEEDED' for f in response['findings'])
