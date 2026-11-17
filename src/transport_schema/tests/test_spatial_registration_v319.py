"""Spatial registration is revision-bound metadata, not authenticated TF proof."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

from backbone_contracts import (SchemaRegistry, SpatialRegistration,
                                SpatialRegistrationValidator, SemanticZones)
from backbone_contracts.resolution.consistency import ResolutionConsistencyChecker
from backbone_contracts.resolution.providers.environment import resolve_zone_resources
from backbone_contracts.validation.bundle import validate_bundle
from backbone_contracts.validation.semantic_environment_validator import SemanticEnvironmentValidator
from backbone_contracts.validation.task_contract_validator import TaskContractValidator
from gui.services import validate_workspace


ROOT = Path(__file__).resolve().parents[1]


def load(name):
    return json.loads((ROOT / 'examples' / name).read_text(encoding='utf-8'))


def fixtures():
    zones = load('semantic_zones/semantic_zones.json')
    resources = {d['environment_id']: d for d in
                 (load('environment_resources/env_lab.json'),
                  load('environment_resources/env_site.json'),
                  load('environment_resources/env_ground_floor.json'))}
    registration = load('spatial_registrations/REG_LAB_BIM_TO_F0.example.json')
    return zones, resources, registration


def codes(report):
    return {f.code for f in report.findings}


def test_schema_registry_and_resolution_family_are_registered():
    assert 'spatial_registration.schema.json' in SchemaRegistry().schemas
    assert ResolutionConsistencyChecker(document_type='spatial_registration').check().valid
    assert ResolutionConsistencyChecker(document_type='semantic_zones').check().valid


def test_new_examples_and_bundle_remain_structurally_consistent():
    zones, resources, reg = fixtures()
    assert SpatialRegistration(reg).registration_id == 'REG_LAB_BIM_TO_F0'
    assert SemanticZones(zones).check_local().valid
    report = SemanticEnvironmentValidator().check(zones, resources, registrations={reg['registration_id']: reg})
    assert report.valid and report.decision == 'REVIEW_REQUIRED'
    bundle = validate_bundle(ROOT / 'examples/contract_bundle')
    assert not any(f.severity == 'ERROR' and (f.code.startswith('ENVIRONMENT.') or
                   f.code.startswith('REGISTRATION.')) for f in bundle.findings)


def test_map_frame_is_revision_bound_not_just_matching_string():
    zones, resources, _ = fixtures()
    altered = deepcopy(zones)
    altered['zones']['MATERIAL_ZONE_00']['geometry_resource_ref']['resource_revision'] = 9
    report = SemanticEnvironmentValidator().check(altered, resources)
    assert not report.valid and 'ENVIRONMENT.REFERENCE' in codes(report)
    altered = deepcopy(zones)
    altered['zones']['MATERIAL_ZONE_00']['geometry_frame_id'] = 'map'
    assert not SemanticZones(altered).check_local().valid


def test_unknown_map_assets_and_topology_are_rejected():
    zones, resources, _ = fixtures()
    altered = deepcopy(zones)
    altered['zones']['MATERIAL_ZONE_00']['geometry_resource_ref']['asset_id'] = 'unknown'
    report = SemanticEnvironmentValidator().check(altered, resources)
    assert not report.valid
    altered = deepcopy(zones)
    altered['zones']['MATERIAL_ZONE_00']['geometry_resource_ref']['resource_id'] = 'ENV_SITE'
    report = SemanticEnvironmentValidator().check(altered, resources)
    assert not report.valid


def test_symmetrical_endpoint_checks_source_and_target():
    zones, resources, reg = fixtures()
    validator = SpatialRegistrationValidator()
    report = validator.check(reg, resources=resources, bim_context=zones['bim_context'])
    assert report.valid and report.decision == 'REVIEW_REQUIRED'
    altered = deepcopy(reg)
    altered['source']['resource_revision'] = 'WRONG_BIM_REV'
    assert not validator.check(altered, resources=resources, bim_context=zones['bim_context']).valid
    altered = deepcopy(reg)
    altered['target']['frame_id'] = 'another_frame'
    assert not validator.check(altered, resources=resources, bim_context=zones['bim_context']).valid
    altered = deepcopy(reg)
    altered['target']['resource_revision'] = 999
    assert not validator.check(altered, resources=resources, bim_context=zones['bim_context']).valid


def test_invalid_quaternion_and_nonfinite_metrics_are_rejected():
    _, _, reg = fixtures()
    validator = SpatialRegistrationValidator()
    altered = deepcopy(reg)
    altered['transform']['rotation_xyzw'] = [0, 0, 0, 0]
    assert 'REGISTRATION.TRANSFORM' in codes(validator.check(altered))
    altered = deepcopy(reg)
    altered['verification']['metrics'] = {'rms_position_error_m': float('nan')}
    assert 'REGISTRATION.METRICS' in codes(validator.check(altered))
    altered = deepcopy(reg)
    altered['transform']['translation_m'][0] = float('inf')
    assert not validator.check(altered).valid


def test_self_declared_verified_does_not_allow_registration_use():
    zones, resources, reg = fixtures()
    altered = deepcopy(reg)
    altered['verification'] = {
        'status': 'VERIFIED', 'method': 'surveyed_control_points',
        'evidence_refs': ['UNAUTHENTICATED_CLAIM'],
        'metrics': {'rms_position_error_m': 0.01, 'max_position_error_m': 0.02,
                    'independent_check_count': 3}, 'observed_at': '2026-11-09T12:00:00Z'}
    result = SpatialRegistrationValidator().check(
        altered, resources=resources, bim_context=zones['bim_context'])
    assert result.decision == 'REVIEW_REQUIRED'
    assert 'REGISTRATION.EVIDENCE_UNTRUSTED' in codes(result)
    output = resolve_zone_resources('MATERIAL_ZONE_00', zones, resources,
                                    {reg['registration_id']: altered})
    assert output['same_frame_assets'][0]['resource_ref'] == {
        'environment_ref': 'ENV_LAB', 'asset_ref': 'occupancy_2d'}
    assert output['registration_candidates'] == []  # Source is BIM, zone geometry is map-local.


def test_bim_zone_proposes_registration_without_promoting_it():
    zones, resources, reg = fixtures()
    altered = deepcopy(zones)
    zone = altered['zones']['LAB_3D_INSPECTION_ZONE']
    zone['geometry_frame_id'] = 'bim_world'
    zone['geometry_resource_ref'] = deepcopy(reg['source'])
    result = resolve_zone_resources('LAB_3D_INSPECTION_ZONE', altered, resources,
                                    {reg['registration_id']: reg})
    assert result['same_frame_assets'] == []
    assert len(result['registration_candidates']) == 1
    assert result['registration_candidates'][0]['registration_usable'] is False


def test_ambiguous_directed_registration_pair_rejected():
    zones, resources, reg = fixtures()
    other = deepcopy(reg)
    other['registration_id'] = 'ANOTHER_ID'
    report = SemanticEnvironmentValidator().check(
        zones, resources, registrations={reg['registration_id']: reg, other['registration_id']: other})
    assert not report.valid and 'REGISTRATION.AMBIGUOUS' in codes(report)


def test_cross_map_transport_does_not_become_autonomous_from_transform():
    zones, resources, reg = fixtures()
    altered = deepcopy(zones)
    destination = altered['zones']['MATERIAL_ZONE_W12']
    destination['geometry_resource_ref'] = {
        'resource_type': 'environment_resource', 'resource_id': 'ENV_GROUND_FLOOR',
        'resource_revision': 1, 'asset_id': 'occupancy_2d', 'frame_id': 'floor_map'}
    destination['geometry_frame_id'] = 'floor_map'
    task = load('tasks/transport.example.json')
    task['destination']['arrival_pose']['frame_id'] = 'floor_map'
    report = TaskContractValidator().check(task, zones=altered, resources=resources)
    assert 'TASK.CROSS_MAP_TRANSITION_UNSUPPORTED' in codes(report)


def test_task_goal_frame_must_match_declared_map_frame():
    zones, resources, _ = fixtures()
    task = load('tasks/transport.example.json')
    task['source']['arrival_pose']['frame_id'] = 'unrelated_map'
    report = TaskContractValidator().check(task, zones=zones, resources=resources)
    assert 'TASK.GOAL_FRAME_MISMATCH' in codes(report)


def test_gui_validates_registration_cross_file_without_evidence_trust():
    zones, resources, reg = fixtures()
    docs = [zones, *resources.values(), reg]
    names = ['zones', *resources, 'reg']
    workspace = [{'id': n, 'path': n + '.json', 'kind': 'auto', 'text': json.dumps(obj)}
                 for n, obj in zip(names, docs)]
    result = validate_workspace(workspace)
    registration = next(x for x in result['documents'] if x['kind'] == 'spatial_registration')
    assert registration['report']['decision'] == 'REVIEW_REQUIRED'
    bad = deepcopy(workspace)
    bad[-1]['text'] = json.dumps({**reg, 'target': {**reg['target'], 'resource_revision': 99}})
    result = validate_workspace(bad)
    registration = next(x for x in result['documents'] if x['kind'] == 'spatial_registration')
    assert registration['report']['decision'] == 'REJECTED'
