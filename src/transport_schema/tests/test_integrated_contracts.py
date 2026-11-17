"""Regression of imported contract relationships and fail-closed offline boundaries."""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path

import pytest

from backbone_contracts import (ContractRepository, RobotProfile, RobotCapabilities,
                                RobotOperatingContext, SemanticZones, EnvironmentResource,
                                VerificationRule, RobotStateProfileContext)
from backbone_contracts.admission.task_admission import assess_task
from backbone_contracts.errors import ContractValidationError, DocumentParseError
from backbone_contracts.resolution.providers.environment import (resolve_topology_resources,
                                                                   resolve_zone_resources)
from backbone_contracts.resolution.providers.verification import provider_candidates
from backbone_contracts.schema_registry import SchemaRegistry
from backbone_contracts.storage.json_codec import strict_json_loads
from backbone_contracts.validation.environment_checks import check_geometry
from backbone_contracts.validation.operating_context_validator import RobotOperatingContextValidator
from backbone_contracts.validation.robot_profile_validator import RobotProfileValidator
from backbone_contracts.validation.semantic_environment_validator import SemanticEnvironmentValidator
from backbone_contracts.validation.verification_rule_validator import VerificationRuleValidator
from backbone_contracts.verification.evidence import verify_phase


ROOT = Path(__file__).resolve().parents[1] / 'examples' / 'contract_bundle'


def load(path: Path):
    return strict_json_loads(path.read_text(encoding='utf-8'))


@pytest.fixture
def bundle():
    folder = ROOT / 'robot_profiles' / 'husky_base_01'
    resources = {doc['environment_id']: doc for doc in
                 (load(path) for path in (ROOT / 'environment_resources').glob('*.json'))}
    return (load(folder / 'robot_profile.json'),
            load(folder / 'assets/capabilities/capabilities.json'),
            load(folder / 'robot_operating_context.json'),
            load(ROOT / 'semantic_zones/semantic_zones.json'),
            resources,
            {path.name.split('.')[0]: load(path)
             for path in (ROOT / 'verification_rules').glob('*.example.json')})


def test_imported_schemas_keep_existing_logical_registry_and_normalized_ids():
    registry = SchemaRegistry()
    assert len(registry.schemas) >= 50
    for name, schema in registry.schemas.items():
        assert schema['$id'].endswith('/' + name) or schema['$id'] == name
    assert registry.schemas['profile_attachment.schema.json']['$id'] == 'attachments/profile_attachment.schema.json'
    assert 'attachment.schema.json' in registry.schemas
    assert 'navigation_verification_rule.schema.json' in registry.schemas


def test_all_supplied_structural_fixtures_are_valid():
    for folder in (ROOT / 'robot_profiles').iterdir():
        RobotProfile(load(folder / 'robot_profile.json'))
        RobotCapabilities(load(folder / 'assets/capabilities/capabilities.json'))
        RobotOperatingContext(load(folder / 'robot_operating_context.json'))
    SemanticZones(load(ROOT / 'semantic_zones/semantic_zones.json'))
    for file in (ROOT / 'environment_resources').glob('*.json'):
        EnvironmentResource(load(file))
    for file in (ROOT / 'verification_rules').glob('*.example.json'):
        VerificationRule(load(file))


def test_profile_capabilities_reference_and_revision_linkage(bundle):
    profile, capabilities, *_ = bundle
    assert RobotProfileValidator().check(profile, capabilities=capabilities).valid
    wrong = deepcopy(capabilities)
    wrong['profile_revision'] = 'stale'
    report = RobotProfileValidator().check(profile, capabilities=wrong)
    assert not report.valid
    assert any('revision' in item.message for item in report.findings)


def test_power_system_optional_does_not_crash_crosscheck(bundle):
    profile, capabilities, *_ = bundle
    profile.pop('power_system')
    assert RobotProfileValidator().check(profile, capabilities=capabilities).valid


@pytest.mark.parametrize('vertices', [
    [[0, 0], [1, 1], [0, 1], [1, 0]],
    [[0, 0], [1, 0], [1, 0], [0, 1]],
    [[0, 0], [1e300, 0], [1e300, 1e300], [0, 1e300]],
])
def test_invalid_navigation_footprints_rejected(bundle, vertices):
    profile, capabilities, *_ = bundle
    capabilities['capability_profiles']['navigation']['navigation_footprint']['polygon_xy_m'] = vertices
    report = RobotProfileValidator().check(profile, capabilities=capabilities)
    assert not report.valid
    assert any('navigation_footprint' in item.message for item in report.findings)


def test_overflow_geometry_fails_without_raising():
    assert check_geometry({'geometry_type': 'polygon_2d',
                           'footprint_xy_m': [[0, 0], [1e300, 0], [1e300, 1e300]]}, 'HUGE')
    assert check_geometry({'geometry_type': 'polygon_2d',
                           'footprint_xy_m': [[0, 0], [1, 1], [2, 2]]}, 'COLLINEAR')


def test_strict_json_rejects_numeric_overflow():
    for bad in ('{"x":1e999}', '{"x":NaN}', '{"x":1,"x":2}'):
        with pytest.raises(DocumentParseError):
            strict_json_loads(bad)


def test_operating_context_is_separate_and_revision_bound(bundle):
    profile, _, context, semantic, *_ = bundle
    assert 'operating_context' not in profile
    assert RobotOperatingContextValidator().check(context, profile=profile,
                                                  semantic_zones=semantic).valid
    context['profile_revision'] = 'stale'
    assert not RobotOperatingContextValidator().check(context, profile=profile).valid


def test_state_projection_does_not_invent_map_assets_or_joints(bundle):
    profile, *_ = bundle
    ctx = RobotStateProfileContext.from_profile(profile)
    assert ctx.data['robot_id'] == profile['robot_id']
    assert ctx.data['profile_revision'] == profile['profile_revision']
    assert ctx.data['subsystems']['mobile_base']
    assert 'map_ref' not in str(ctx.data)
    assert 'manipulator_joints' not in ctx.data


def test_environment_candidates_preserve_resource_revision_and_explicit_ref(bundle):
    _, _, _, semantic, resources, _ = bundle
    result = resolve_zone_resources('MATERIAL_ZONE_00', semantic, resources)
    assert result['topology_ref'] == 'LAB_ROOM'
    assert result['environment_revisions']['ENV_LAB'] == resources['ENV_LAB']['revision']
    assets = result['same_frame_assets']
    assert any(a['resource_ref'] == {'environment_ref': 'ENV_LAB', 'asset_ref': 'occupancy_2d'}
               for a in assets)
    assert all(a['environment_revision'] == resources[a['resource_ref']['environment_ref']]['revision']
               for a in assets)
    assert 'registered' not in result
    assert 'ENV_LAB' in resolve_topology_resources('LAB_ROOM', semantic, resources)['associated_environment_refs']


def test_environment_structure_and_static_warning_not_pass(bundle):
    _, _, _, semantic, resources, _ = bundle
    report = SemanticEnvironmentValidator().check(semantic, resources, root=ROOT)
    assert report.valid and report.decision == 'REVIEW_REQUIRED'
    assert any('unverified' in item.code.lower() for item in report.findings)
    wrong = deepcopy(resources)
    wrong['ENV_LAB']['topology_refs'] = ['DOES_NOT_EXIST']
    assert not SemanticEnvironmentValidator().check(semantic, wrong).valid


def test_verification_rule_requires_real_providers_and_tolerances(bundle):
    _, caps, _, _, _, rules = bundle
    navigation = rules['navigation']
    report = VerificationRuleValidator().check(navigation, capabilities=caps)
    assert report.decision == 'REVIEW_REQUIRED'
    assert any(f.code == 'VERIFICATION.UNRESOLVED_TOLERANCE' for f in report.findings)
    assert provider_candidates(caps['capability_profiles'], 'navigation', 'goal_position')
    bad = deepcopy(caps)
    del bad['capability_profiles']['navigation']
    assert not VerificationRuleValidator().check(navigation, capabilities=bad).valid


def test_offline_admission_never_approves_motion(bundle):
    profile, caps, context, semantic, resources, rules = bundle
    task = {'task_id': 'T1', 'task_revision': 'r1', 'task_type': 'navigation',
            'robot_id': profile['robot_id'], 'zone_ref': 'MATERIAL_ZONE_00',
            'verification_rule_id': rules['navigation']['verification_rule_id']}
    decision = assess_task(task, profile=profile, capabilities=caps,
                           operating_context=context, semantic_zones=semantic,
                           resources=resources, rule=rules['navigation'])
    assert decision.result != 'APPROVED'
    task['zone_ref'] = 'INVALID'
    assert assess_task(task, profile=profile, capabilities=caps,
                       operating_context=context, semantic_zones=semantic,
                       resources=resources, rule=rules['navigation']).result == 'REJECTED'


def test_revisioned_repository_refuses_overwrite_and_validates(tmp_path, bundle):
    profile, *_ = bundle
    repo = ContractRepository(tmp_path, 'robot_profile', 'robot_profile.schema.json',
                              identity_field='robot_id', revision_field='profile_revision')
    repo.register_revision(profile)
    assert repo.revision(profile['robot_id'], profile['profile_revision']) == profile
    with pytest.raises(FileExistsError):
        repo.register_revision(profile)
    bad = dict(profile)
    bad.pop('identity')
    with pytest.raises(ContractValidationError):
        repo.register_revision(bad)


def evidence(*, check_id='payload_absent_from_carrier_after_unloading', observed=True,
             execution_id='EX1', evidence_id='EV1', method='state_quality_check',
             provider_id='state_payload_reader', phase='delivery'):
    return {'task_id': 'T1', 'task_revision': 'r1', 'execution_id': execution_id,
            'robot_id': 'husky_base_01', 'phase': phase, 'check_id': check_id,
            'evidence_id': evidence_id, 'observed_at': '2026-10-30T10:30:00Z',
            'method': method, 'provider_id': provider_id, 'observed': observed}


def test_missing_evidence_cannot_pass(bundle):
    _, caps, _, _, _, rules = bundle
    result = verify_phase(rules['transport'], caps, phase='delivery',
                          task_id='T1', task_revision='r1', execution_id='EX1',
                          robot_id='husky_base_01', expected={}, observations=[],
                          now=datetime(2026, 10, 30, 10, 30, tzinfo=timezone.utc),
                          max_age_s=3, trusted_evidence_ids=frozenset())
    assert result.status == 'UNKNOWN'


def test_untrusted_self_assertion_cannot_pass(bundle):
    _, caps, _, _, _, rules = bundle
    obs = evidence()
    obs['source_verified'] = True  # Untrusted self-declaration is ignored.
    result = verify_phase(rules['transport'], caps, phase='delivery',
                          task_id='T1', task_revision='r1', execution_id='EX1',
                          robot_id='husky_base_01',
                          expected={'payload_absent_from_carrier_after_unloading': True},
                          observations=[obs],
                          now=datetime(2026, 10, 30, 10, 30, tzinfo=timezone.utc),
                          max_age_s=3, trusted_evidence_ids=frozenset())
    assert result.status == 'UNKNOWN'


def test_empty_carrier_cannot_be_verified_delivery_even_with_observation(bundle):
    _, caps, _, _, _, rules = bundle
    cands = provider_candidates(caps['capability_profiles'], 'material_transport',
                                'payload_absent_from_carrier_after_unloading')
    assert cands
    obs = evidence(provider_id=cands[0].provider_id, method=cands[0].method)
    result = verify_phase(rules['transport'], caps, phase='delivery',
                          task_id='T1', task_revision='r1', execution_id='EX1',
                          robot_id='husky_base_01',
                          expected={'payload_absent_from_carrier_after_unloading': True},
                          observations=[obs],
                          now=datetime(2026, 10, 30, 10, 30, tzinfo=timezone.utc),
                          max_age_s=3, trusted_evidence_ids=frozenset({'EV1'}))
    assert result.status == 'UNKNOWN'
    assert result.checks[0].status == 'PASS'


def test_wrong_execution_and_stale_observation_cannot_pass(bundle):
    _, caps, _, _, _, rules = bundle
    candidates = provider_candidates(caps['capability_profiles'], 'material_transport',
                                     'payload_absent_from_carrier_after_unloading')
    obs = evidence(provider_id=candidates[0].provider_id, method=candidates[0].method,
                   execution_id='OTHER')
    kw = dict(rule=rules['transport'], capabilities=caps, phase='delivery',
              task_id='T1', task_revision='r1', execution_id='EX1', robot_id='husky_base_01',
              expected={'payload_absent_from_carrier_after_unloading': True},
              now=datetime(2026, 10, 30, 10, 30, tzinfo=timezone.utc),
              max_age_s=3, trusted_evidence_ids=frozenset({'EV1'}))
    assert verify_phase(observations=[obs], **kw).checks[0].status == 'UNKNOWN'
    obs['execution_id'] = 'EX1'
    kw['now'] = datetime(2026, 10, 30, 11, 30, tzinfo=timezone.utc)
    assert verify_phase(observations=[obs], **kw).checks[0].status == 'UNKNOWN'


def test_known_navigation_position_pass_fail_with_explicit_tolerance(bundle):
    _, caps, _, _, _, rules = bundle
    rule = deepcopy(rules['navigation'])
    rule['completion']['rules'] = {'goal_position': {'enabled': True, 'tolerance_m': 0.1, 'axes': 'xy'}}
    candidates = provider_candidates(caps['capability_profiles'], 'navigation', 'goal_position')
    assert candidates
    obs = evidence(check_id='goal_position', observed={'x': 0.05, 'y': 0.0},
                   phase='completion', provider_id=candidates[0].provider_id,
                   method=candidates[0].method)
    kw = dict(rule=rule, capabilities=caps, phase='completion', task_id='T1',
              task_revision='r1', execution_id='EX1', robot_id='husky_base_01',
              expected={'goal_position': {'x': 0, 'y': 0}},
              now=datetime(2026, 10, 30, 10, 30, tzinfo=timezone.utc),
              max_age_s=3, trusted_evidence_ids=frozenset({'EV1'}))
    assert verify_phase(observations=[obs], **kw).status == 'PASS'
    obs['observed'] = {'x': 2, 'y': 0}
    assert verify_phase(observations=[obs], **kw).status == 'FAIL'
    obs2 = dict(obs, evidence_id='EV2', observed={'x': 0, 'y': 0})
    kw['trusted_evidence_ids'] = frozenset({'EV1','EV2'})
    assert verify_phase(observations=[obs, obs2], **kw).status == 'UNKNOWN'


def test_bundle_report_distinguishes_schema_valid_from_unverified_admission():
    from backbone_contracts.validation.bundle import validate_bundle

    report = validate_bundle(ROOT)
    assert report.decision == 'REVIEW_REQUIRED'
    assert not report.valid
    assert not any(item.severity == 'ERROR' for item in report.findings)
    assert any(item.code == 'VERIFICATION.UNRESOLVED_TOLERANCE' for item in report.findings)
    assert any(item.code == 'ROBOT.HARDWARE_UNVERIFIED' for item in report.findings)


def test_bundle_cli_returns_nonzero_for_missing_operational_checks(capsys):
    from backbone_contracts.cli import main

    assert main(['validate-bundle', str(ROOT)]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload['decision'] == 'REVIEW_REQUIRED'
    assert payload['valid'] is False
