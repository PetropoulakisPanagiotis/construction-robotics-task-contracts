"""Payload evidence providers live in payload_assessment, not material_transport."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path

import pytest

from backbone_contracts import RobotCapabilities, RobotProfile, VerificationRule
from backbone_contracts.errors import ContractValidationError
from backbone_contracts.resolution.providers.verification import provider_candidates
from backbone_contracts.validation.robot_profile_validator import RobotProfileValidator
from backbone_contracts.validation.verification_rule_validator import VerificationRuleValidator
from backbone_contracts.verification.evidence import verify_phase


ROOT = Path(__file__).resolve().parents[1] / 'examples'
CHECK_PROVIDERS = {
    'payload_secured': ('human_loading_and_handover', 'human_attestation'),
    'payload_in_transport_position': ('transport_position_visual_observation', 'vlm_assessment'),
    'payload_absent_from_carrier_after_unloading': ('transport_position_visual_observation', 'vlm_assessment'),
}


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding='utf-8'))


@pytest.mark.parametrize('robot_id', ['husky_01', 'husky_base_01'])
@pytest.mark.parametrize('bundle', [False, True])
def test_capability_provider_ownership_and_revisions(robot_id, bundle):
    if bundle:
        folder = ROOT / 'contract_bundle' / 'robot_profiles' / robot_id
        profile_path = folder / 'robot_profile.json'
        capabilities_path = folder / 'assets/capabilities/capabilities.json'
    else:
        profile_path = ROOT / 'robot_profiles' / f'{robot_id}_profile.json'
        capabilities_path = ROOT / 'capabilities' / f'{robot_id}_capabilities.json'

    profile = RobotProfile.load(profile_path)
    capabilities = RobotCapabilities.load(capabilities_path)
    assert RobotProfileValidator().check(profile.to_dict(),
                                         capabilities=capabilities.to_dict()).valid
    assert capabilities.check_local().valid
    cp = capabilities.capability_profiles
    assert 'verification_support' not in cp['material_transport']
    assert cp['material_transport']['requires_capabilities'] == ['navigation', 'payload_assessment']
    assert profile.to_dict()['artifacts'][-1]['revision'] == capabilities.capability_revision
    for check_id, (provider_id, method) in CHECK_PROVIDERS.items():
        direct = provider_candidates(cp, 'payload_assessment', check_id)
        inherited = provider_candidates(cp, 'material_transport', check_id)
        assert [(provider.owner_capability, provider.provider_id, provider.method)
                for provider in direct] == [('payload_assessment', provider_id, method)]
        assert [(provider.owner_capability, provider.provider_id, provider.method,
                 provider.dependency_path) for provider in inherited] == [
                    ('payload_assessment', provider_id, method,
                     ('material_transport', 'payload_assessment'))]


def test_transport_rule_api_inherits_payload_assessment_providers():
    capabilities = RobotCapabilities.load(ROOT / 'capabilities/husky_01_capabilities.json')
    rule = VerificationRule.load(ROOT / 'verification_rules/transport_verification_rule.json')
    candidates = rule.candidates(capabilities.to_dict())
    for phase, check_id in (('loading', 'payload_secured'),
                            ('loading', 'payload_in_transport_position'),
                            ('delivery', 'payload_absent_from_carrier_after_unloading')):
        resolved = candidates[phase][check_id]
        assert len(resolved) == 1
        assert resolved[0]['owner_capability'] == 'payload_assessment'
        assert resolved[0]['dependency_path'] == ['material_transport', 'payload_assessment']
    report = VerificationRuleValidator().check(rule.to_dict(),
                                               capabilities=capabilities.to_dict())
    assert report.valid
    assert not any(f.code == 'VERIFICATION.NO_PROVIDER' for f in report.findings)


def test_material_transport_rejects_duplicate_provider_declarations():
    capabilities = RobotCapabilities.load(ROOT / 'capabilities/husky_01_capabilities.json').to_dict()
    capabilities['capability_profiles']['material_transport']['verification_support'] = {
        'evidence_providers': [deepcopy(
            capabilities['capability_profiles']['payload_assessment']['verification_support']
            ['evidence_providers'][1])]}
    with pytest.raises(ContractValidationError):
        RobotCapabilities(capabilities)


def test_visual_assessment_cannot_claim_payload_secured():
    capabilities = RobotCapabilities.load(ROOT / 'capabilities/husky_01_capabilities.json').to_dict()
    provider = capabilities['capability_profiles']['payload_assessment']['verification_support']['evidence_providers'][1]
    assert provider['method'] == 'vlm_assessment'
    provider['supported_checks'].append('payload_secured')
    profile = load(ROOT / 'robot_profiles/husky_01_profile.json')
    report = RobotProfileValidator().check(profile, capabilities=capabilities)
    assert not report.valid
    assert any('visual method cannot independently establish' in f.message
               for f in report.findings)


def test_human_secured_evidence_requires_authentication():
    capabilities = RobotCapabilities.load(ROOT / 'capabilities/husky_01_capabilities.json').to_dict()
    rule = VerificationRule.load(ROOT / 'verification_rules/transport_verification_rule.json').to_dict()
    observation = {
        'task_id': 'T1', 'task_revision': 4, 'execution_id': 'EX1',
        'robot_id': 'husky_01', 'phase': 'loading', 'check_id': 'payload_secured',
        'evidence_id': 'EV1', 'observed_at': '2026-11-09T12:00:00Z',
        'method': 'human_attestation', 'provider_id': 'human_loading_and_handover',
        'observed': True,
    }
    arguments = dict(rule=rule, capabilities=capabilities, phase='loading',
                     task_id='T1', task_revision=4, execution_id='EX1', robot_id='husky_01',
                     expected={'payload_secured': True}, observations=[observation],
                     now=datetime(2026, 11, 9, 12, 0, tzinfo=timezone.utc), max_age_s=30)
    untrusted = verify_phase(trusted_evidence_ids=frozenset(), **arguments)
    assert next(c for c in untrusted.checks if c.check_id == 'payload_secured').status == 'UNKNOWN'
    trusted = verify_phase(trusted_evidence_ids=frozenset({'EV1'}), **arguments)
    assert next(c for c in trusted.checks if c.check_id == 'payload_secured').status == 'PASS'
    # The other required loading checks lack observations, so phase PASS is not implied.
    assert trusted.status == 'UNKNOWN'
