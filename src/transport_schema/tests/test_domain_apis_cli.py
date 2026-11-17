"""Domain API, immutable registry and CLI regression for imported contracts."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pytest

from backbone_contracts import (ContractCatalog, RobotProfile, RobotCapabilities,
                                RobotOperatingContext, SemanticZones, EnvironmentResource,
                                VerificationRule)
from backbone_contracts.cli import main
from backbone_contracts.errors import ContractValidationError
from backbone_contracts.storage.json_store import JsonStore
from backbone_contracts.types.enums import TaskFamily, ZoneOperation, TopologyClass


ROOT = Path(__file__).resolve().parents[1] / 'examples' / 'contract_bundle'
PROFILE = ROOT / 'robot_profiles/husky_base_01/robot_profile.json'
CAPS = ROOT / 'robot_profiles/husky_base_01/assets/capabilities/capabilities.json'
CONTEXT = ROOT / 'robot_profiles/husky_base_01/robot_operating_context.json'
ZONES = ROOT / 'semantic_zones/semantic_zones.json'
RESOURCES = ROOT / 'environment_resources'
RULE = ROOT / 'verification_rules/navigation.example.json'


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def test_model_domain_properties_and_defensive_accessors():
    profile = RobotProfile.load(PROFILE)
    assert profile.robot_id == 'husky_base_01'
    assert profile.profile_revision
    assert profile.carriers['husky_flat_platform_v1']['type'] == 'flat_platform'
    profile.carriers['husky_flat_platform_v1']['type'] = 'BAD'
    assert profile.carriers['husky_flat_platform_v1']['type'] == 'flat_platform'
    assert profile.motion_limits['max_linear_velocity_mps'] is None
    assert profile.check_consistency(load(CAPS)).valid

    caps = RobotCapabilities.load(CAPS)
    assert caps.capability_revision
    assert caps.capability('navigation')
    assert caps.check_consistency(profile.to_dict()).valid
    assert not caps.check_local().findings

    context = RobotOperatingContext.load(CONTEXT)
    assert context.profile_revision == profile.profile_revision
    assert context.revision and context.authorized_zone_refs
    assert context.check_consistency(profile=profile.to_dict(),
                                     semantic_zones=load(ZONES)).valid


def test_semantics_environment_and_rule_resolution_apis():
    zones = SemanticZones.load(ZONES)
    assert zones.revision == 8
    assert 'MATERIAL_ZONE_00' in zones.zones
    assert zones.zone('MATERIAL_ZONE_00')['topology_ref'] == 'LAB_ROOM'
    resources = {doc['environment_id']: doc for doc in
                 (load(path) for path in RESOURCES.glob('*.json'))}
    result = zones.candidates('MATERIAL_ZONE_00', resources)
    assert result['environment_revisions']['ENV_LAB'] == 1
    assert any(item['resource_ref'] == {'environment_ref': 'ENV_LAB',
                                       'asset_ref': 'occupancy_2d'}
               for item in result['same_frame_assets'])
    environment = EnvironmentResource(resources['ENV_LAB'])
    assert environment.resource_ref('occupancy_2d') == {
        'environment_ref': 'ENV_LAB', 'asset_ref': 'occupancy_2d'}
    assert environment.revision == 1
    rule = VerificationRule.load(RULE)
    assert rule.task_type is TaskFamily.NAVIGATION
    assert rule.verification_rule_id
    assert rule.enabled_checks
    matches = rule.candidates(load(CAPS))
    assert any(matches['completion'].values())
    assert ZoneOperation.LOADING.value == 'loading'
    assert TopologyClass.SPACE.value == 'bot:Space'


def test_structure_is_not_cross_file_validation():
    bad_caps = load(CAPS)
    bad_caps['profile_revision'] = 'wrong'
    assert RobotCapabilities(bad_caps).validate().valid
    assert not RobotCapabilities(bad_caps).check_consistency(load(PROFILE)).valid


def test_local_invalid_geometry_and_dependency_are_rejected():
    caps = load(CAPS)
    caps['capability_profiles']['navigation']['navigation_footprint']['polygon_xy_m'] = [
        [0, 0], [1, 1], [0, 1], [1, 0]]
    assert not RobotCapabilities(caps).check_local().valid
    zones = load(ZONES)
    zones['zones']['MATERIAL_ZONE_00']['extent']['footprint_xy_m'] = [
        [0, 0], [1, 1], [0, 1], [1, 0]]
    assert not SemanticZones(zones).check_local().valid


def test_offline_models_save_and_load_atomic(tmp_path):
    model = RobotProfile.load(PROFILE)
    target = tmp_path / 'profile.json'
    model.save(target)
    assert RobotProfile.load(target).to_dict() == model.to_dict()
    with pytest.raises(FileExistsError):
        model.save(target)
    model.set_value('identity.model', 'Test draft')
    assert RobotProfile.load(target).identity['model'] != 'Test draft'
    model.save(target, overwrite=True)
    assert RobotProfile.load(target).identity['model'] == 'Test draft'


@pytest.mark.parametrize('family,path,identity,revision', [
    ('robot_profile', PROFILE, 'husky_base_01', None),
    ('capabilities', CAPS, 'husky_base_01', None),
    ('operating_context', CONTEXT, 'husky_base_01', None),
    ('semantic_zones', ZONES, 'semantic_zones', '8'),
    ('environment_resource', RESOURCES / 'ENV_LAB.json', 'ENV_LAB', '1'),
    ('verification_rule', RULE, None, None),
])
def test_catalog_register_exact_revision_duplicate_guard(tmp_path, family, path, identity, revision):
    catalog = ContractCatalog(tmp_path)
    document = load(path)
    registered = catalog.register(family, document)
    actual_identity, actual_revision = registered['identity'], registered['revision']
    assert actual_identity == (identity or document['verification_rule_id'])
    if revision is not None:
        assert actual_revision == revision
    if family == 'verification_rule':
        assert len(actual_revision) == 64
    assert catalog.revision(family, actual_identity, actual_revision) == document
    assert catalog.list_revisions(family, actual_identity) == [actual_revision]
    with pytest.raises(FileExistsError):
        catalog.register(family, document)
    with pytest.raises(ValueError, match='immutable'):
        JsonStore()._require_offline_edit_target(Path(registered['path']))
    with pytest.raises(FileNotFoundError):
        catalog.revision(family, actual_identity, 'nonexistent')


def test_registry_local_invariants_enforced(tmp_path):
    document = load(CAPS)
    document['capability_profiles']['navigation']['navigation_footprint']['polygon_xy_m'] = [
        [0, 0], [1, 1], [0, 1], [1, 0]]
    with pytest.raises(ContractValidationError):
        ContractCatalog(tmp_path).register('capabilities', document)


def test_cli_validate_cross_vs_structure(capsys):
    assert main(['validate', 'robot_profile', str(PROFILE)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result['validation_scope'] == 'STRUCTURE_AND_LOCAL_CHECKS'
    assert main(['validate', 'robot_profile', str(PROFILE), '--capabilities', str(CAPS)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result['validation_scope'] == 'STRUCTURE_AND_CONSISTENCY'


def test_cli_edit_delete_and_invalid_edit_rollback(tmp_path, capsys):
    target = tmp_path / 'profile.json'
    target.write_text(PROFILE.read_text(encoding='utf-8'), encoding='utf-8')
    assert main(['get', 'robot_profile', str(target), 'profile_revision']) == 0
    assert capsys.readouterr().out.strip() == load(PROFILE)['profile_revision']
    assert main(['set', 'robot_profile', str(target), 'identity.model', 'OfflineTest', '--string']) == 0
    capsys.readouterr()
    assert RobotProfile.load(target).identity['model'] == 'OfflineTest'
    before = target.read_bytes()
    assert main(['set', 'robot_profile', str(target), 'identity', '{}', '--json']) == 2
    capsys.readouterr()
    assert target.read_bytes() == before
    assert main(['delete', 'robot_profile', str(target), 'identity.robot_type']) == 2
    capsys.readouterr()
    assert target.read_bytes() == before
    assert main(['set', 'robot_profile', str(target), 'identity.model', 'OfflineTest2', '--string',
                 '--output', str(tmp_path / 'new_profile.json')]) == 0
    capsys.readouterr()
    assert RobotProfile.load(target).identity['model'] == 'OfflineTest'


def test_cli_edit_uses_cross_consistency_when_supplied(tmp_path, capsys):
    target = tmp_path / 'capabilities.json'
    document = load(CAPS)
    target.write_text(CAPS.read_text(encoding='utf-8'), encoding='utf-8')
    result = main(['set', 'capabilities', str(target), 'profile_revision', 'stale', '--string',
                   '--profile', str(PROFILE)])
    assert result == 2
    capsys.readouterr()
    assert load(target)['profile_revision'] == document['profile_revision']


def test_cli_registry_resolution_and_immutability(tmp_path, capsys):
    registry = tmp_path / 'registered'
    assert main(['register', 'semantic_zones', str(ZONES), '--registry-root', str(registry)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result['revision'] == '8'
    assert main(['list-revisions', 'semantic_zones', 'semantic_zones',
                 '--registry-root', str(registry)]) == 0
    assert json.loads(capsys.readouterr().out) == ['8']
    assert main(['show', 'semantic_zones', 'semantic_zones', '8',
                 '--registry-root', str(registry)]) == 0
    assert json.loads(capsys.readouterr().out) == load(ZONES)
    assert main(['set', 'semantic_zones', result['path'], 'validated', 'true', '--json']) == 2
    capsys.readouterr()
    assert not load(Path(result['path']))['validated']
    assert main(['resolve', 'semantic_zones', str(ZONES), '--zone-ref', 'MATERIAL_ZONE_00',
                 '--resources-dir', str(RESOURCES)]) == 0
    candidate = json.loads(capsys.readouterr().out)['candidates']
    assert candidate['environment_revisions']['ENV_LAB'] == 1


def test_cli_verification_resolution_and_preview(tmp_path, capsys):
    assert main(['resolve', 'verification_rule', str(RULE), '--capabilities', str(CAPS)]) == 2
    result = json.loads(capsys.readouterr().out)
    assert result['candidates']['completion']
    assert result['runtime_admission'] == 'NOT_ASSESSED'
    expected = tmp_path / 'expected.json'
    observed = tmp_path / 'observed.json'
    expected.write_text('{}')
    observed.write_text('[]')
    result = main(['verify-phase', str(RULE), '--capabilities', str(CAPS), '--expected', str(expected),
                   '--observations', str(observed), '--phase', 'completion', '--task-id', 'T1',
                   '--task-revision', 'r1', '--execution-id', 'E1', '--robot-id', 'husky_base_01',
                   '--now', '2026-10-30T10:30:00Z', '--max-age', '10'])
    assert result == 2
    report = json.loads(capsys.readouterr().out)
    assert report['status'] == 'UNKNOWN'
    assert report['execution_verified'] is False
