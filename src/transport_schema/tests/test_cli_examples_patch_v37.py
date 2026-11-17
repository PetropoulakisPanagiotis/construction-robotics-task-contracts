"""Complete offline JSON draft editing and example-driven CLI regression."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from backbone_contracts.base import delete_path, get_path, set_path
from backbone_contracts.cli import main
from backbone_contracts.cli_contracts.examples import example_catalog, example_document
from backbone_contracts.models.schema_contract import SchemaBindingValidator
from backbone_contracts.storage.contract_catalog import CONTRACT_TYPES
from backbone_contracts.storage.json_patch import apply_patch


def write(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')


def load(path: Path) -> dict:
    return json.loads(path.read_text(encoding='utf-8'))


def test_every_current_example_validates_against_its_actual_schema():
    for name, record in example_catalog().items():
        document, _ = example_document(name)
        if record['status'] != 'SCHEMA_VALID':
            assert record['family'] == 'json_draft'
            continue
        family = record['family']
        schema = ('robot_state.schema.json' if family == 'robot_state' else
                  CONTRACT_TYPES[family][0].schema_name)
        assert SchemaBindingValidator(schema).check(document).valid, name


def test_example_profiles_and_contexts_have_distinct_revision_objects():
    for identity in ('husky_base_01', 'husky_01', 'arm_demo_01'):
        profile, _ = example_document(identity + '_profile')
        caps, _ = example_document(identity + '_capabilities')
        context, _ = example_document(identity + '_operating_context')
        assert profile['robot_id'] == caps['robot_id'] == context['robot_id']
        assert caps['profile_revision'] == profile['profile_revision']
        assert context['profile_revision'] == profile['profile_revision']
        assert 'operating_context' not in profile
        assert 'revision' in context
        assert profile['base_motion_limits']['max_linear_velocity_mps'] is None if 'base_motion_limits' in profile else True


def test_all_current_map_examples_are_environment_resource_declarations():
    for name in ('env_lab', 'env_site', 'env_ground_floor'):
        document, _ = example_document(name)
        assert document['schema_version'] == '1.0'
        assert document['environment_id'].startswith('ENV_')
        assert document['assets']
    assert not any(name.startswith('legacy_') for name in example_catalog())


def test_json_pointer_arrays_and_escape_sequences():
    data = {'sensors': [{'sensor_id': 's0'}, {'sensor_id': 's1'}],
            'a/b': {'~key': 1}}
    assert get_path(data, '/sensors/0/sensor_id') == 's0'
    assert get_path(data, '/a~1b/~0key') == 1
    set_path(data, '/sensors/-', {'sensor_id': 's2'})
    assert len(data['sensors']) == 3
    set_path(data, '/sensors/1/sensor_id', 'edited', create=False)
    assert data['sensors'][1]['sensor_id'] == 'edited'
    delete_path(data, '/sensors/0')
    assert data['sensors'][0]['sensor_id'] == 'edited'
    with pytest.raises((IndexError, ValueError)):
        set_path(data, '/sensors/01', {'sensor_id': 'invalid'})
    with pytest.raises(ValueError):
        get_path(data, '/a~2b')


def test_json_patch_is_atomic_and_uses_array_insertion():
    data = {'values': [10, 30], 'enabled': False}
    ops = [{'op': 'test', 'path': '/enabled', 'value': False},
           {'op': 'add', 'path': '/values/1', 'value': 20},
           {'op': 'replace', 'path': '/enabled', 'value': True},
           {'op': 'remove', 'path': '/values/0'}]
    patched = apply_patch(data, ops)
    assert patched == {'values': [20, 30], 'enabled': True}
    assert data['values'] == [10, 30]
    with pytest.raises(ValueError):
        apply_patch(data, [{'op': 'test', 'path': '/enabled', 'value': True}])


def test_cli_init_and_array_edit_with_schema(tmp_path):
    target = tmp_path / 'profile.json'
    assert main(['init', 'robot_profile', str(target), '--example', 'husky_base_01_profile']) == 0
    assert main(['set', 'robot_profile', str(target), '/sensors/0/model', 'OS-UNVERIFIED', '--string']) == 0
    assert load(target)['sensors'][0]['model'] == 'OS-UNVERIFIED'
    assert main(['validate', 'robot_profile', str(target)]) == 0


def test_cli_patch_failure_leaves_original_unchanged(tmp_path):
    target = tmp_path / 'rule.json'
    assert main(['init', 'verification_rule', str(target), '--example', 'navigation_verification_rule']) == 0
    before = target.read_bytes()
    patch = tmp_path / 'patch.json'
    write(patch, [{'op': 'replace', 'path': '/completion/rules/goal_position/tolerance_m',
                   'value': -1}])
    assert main(['patch', 'verification_rule', str(target), str(patch)]) == 2
    assert target.read_bytes() == before
    write(patch, [{'op': 'test', 'path': '/verification_rule_id', 'value': 'not_this_rule'},
                  {'op': 'replace', 'path': '/description', 'value': 'invalid'}])
    assert main(['patch', 'verification_rule', str(target), str(patch)]) == 2
    assert target.read_bytes() == before


def test_cli_patch_can_change_multiple_fields_once(tmp_path):
    target = tmp_path / 'profile.json'
    assert main(['init', 'robot_profile', str(target), '--example', 'husky_base_01_profile']) == 0
    before = load(target)
    patch = tmp_path / 'patch.json'
    write(patch, [{'op': 'test', 'path': '/profile_revision', 'value': before['profile_revision']},
                  {'op': 'replace', 'path': '/profile_revision', 'value': 'candidate_rev_002'},
                  {'op': 'replace', 'path': '/identity/model', 'value': 'Candidate configuration'}])
    assert main(['patch', 'robot_profile', str(target), str(patch), '--dry-run']) == 0
    assert load(target) == before
    assert main(['patch', 'robot_profile', str(target), str(patch)]) == 0
    assert load(target)['profile_revision'] == 'candidate_rev_002'


def test_only_schema_compatible_examples_are_distributed(tmp_path):
    assert all(entry['status'] == 'SCHEMA_VALID' for entry in example_catalog().values())
    target = tmp_path / 'resource.json'
    assert main(['examples', 'copy', 'env_lab', str(target)]) == 0
    assert main(['validate', 'environment_resource', str(target)]) == 0


def test_cli_instances_and_schema(tmp_path):
    assert main(['init', 'environment_resource', str(tmp_path / 'valid.json'),
                 '--example', 'env_site']) == 0
    write(tmp_path / 'bad.json', {'schema_version': '1.0'})
    assert main(['instances', 'environment_resource', str(tmp_path)]) == 2
    assert main(['schema', 'environment_resource']) == 0


def test_registered_revision_cannot_be_patched(tmp_path):
    template = tmp_path / 'draft.json'
    registry = tmp_path / 'registry'
    patch = tmp_path / 'change.json'
    assert main(['init', 'environment_resource', str(template), '--example', 'env_lab']) == 0
    assert main(['register', 'environment_resource', str(template), '--registry-root', str(registry)]) == 0
    entry = registry / 'environment_resource' / 'ENV_LAB' / '1.json'
    original = entry.read_bytes()
    write(patch, [{'op': 'replace', 'path': '/revision', 'value': 2}])
    assert main(['patch', 'environment_resource', str(entry), str(patch)]) == 2
    assert entry.read_bytes() == original


def test_untyped_draft_patch_does_not_claim_contract_validation(tmp_path, capsys):
    target = tmp_path / 'transport_task.json'
    patch = tmp_path / 'patch.json'
    write(target, {'task_id': 't1', 'waypoints': ['A']})
    write(patch, [{'op': 'add', 'path': '/waypoints/-', 'value': 'B'}])
    assert main(['draft', 'patch', str(target), str(patch)]) == 0
    assert load(target)['waypoints'] == ['A', 'B']
    result = capsys.readouterr().out
    assert 'SYNTAX_ONLY_NO_DOMAIN_SCHEMA' in result
    assert 'false' in result.lower()

@pytest.mark.parametrize('family,example,path,value', [
    ('robot_profile', 'arm_demo_01_profile', '/identity/model', 'Test arm'),
    ('capabilities', 'husky_base_01_capabilities',
     '/capability_profiles/navigation/description', 'Test navigation config'),
    ('operating_context', 'husky_base_01_operating_context',
     '/revision', 'ctx_draft_v02'),
    ('semantic_zones', 'semantic_zones',
     '/zones/MATERIAL_ZONE_00/allowed_operations/-', 'transit'),
    ('environment_resource', 'env_lab', '/notes', 'Candidate only'),
    ('verification_rule', 'inspection_verification_rule', '/description', 'Test data-acquisition rule'),
])
def test_each_domain_family_can_edit_json_pointer_fields(tmp_path, family, example, path, value):
    target = tmp_path / f'{family}.json'
    assert main(['init', family, str(target), '--example', example]) == 0
    assert main(['set', family, str(target), path, value, '--string', '--create']) == 0
    if path.endswith('/-'):
        assert 'transit' in load(target)['zones']['MATERIAL_ZONE_00']['allowed_operations']
    else:
        assert get_path(load(target), path) == value
    assert main(['validate', family, str(target)]) == 0


def test_cross_file_consistency_is_enforced_on_cli_edit(tmp_path):
    profile, _ = example_document('husky_base_01_profile')
    caps, _ = example_document('husky_base_01_capabilities')
    target = tmp_path / 'capabilities.json'
    companion = tmp_path / 'profile.json'
    write(target, caps)
    write(companion, profile)
    before = target.read_bytes()
    assert main(['set', 'capabilities', str(target), 'profile_revision',
                 'not_the_profile_revision', '--string', '--profile', str(companion)]) == 2
    assert target.read_bytes() == before


def test_patch_to_new_output_never_overwrites_existing_target(tmp_path):
    origin = tmp_path / 'origin.json'
    destination = tmp_path / 'destination.json'
    patch = tmp_path / 'patch.json'
    assert main(['init', 'environment_resource', str(origin), '--example', 'env_lab']) == 0
    write(patch, [{'op': 'replace', 'path': '/revision', 'value': 2}])
    assert main(['patch', 'environment_resource', str(origin), str(patch),
                 '--output', str(destination)]) == 0
    assert load(origin)['revision'] == 1
    assert load(destination)['revision'] == 2
    assert main(['patch', 'environment_resource', str(origin), str(patch),
                 '--output', str(destination)]) == 2
    assert load(destination)['revision'] == 2


def test_robot_state_example_init_and_instances(tmp_path):
    path = tmp_path / 'robot_state.json'
    assert main(['init', 'robot_state', str(path), '--example', 'husky_fixed_state']) == 0
    assert main(['instances', 'robot_state', str(tmp_path)]) == 0


def test_invalid_polygon_patch_does_not_write(tmp_path):
    path = tmp_path / 'zones.json'
    patch = tmp_path / 'patch.json'
    assert main(['init', 'semantic_zones', str(path), '--example', 'semantic_zones']) == 0
    before = path.read_bytes()
    write(patch, [{'op': 'replace', 'path': '/zones/MATERIAL_ZONE_00/extent/footprint_xy_m',
                   'value': [[0, 0], [1, 1], [1, 0], [0, 1]]}])
    assert main(['patch', 'semantic_zones', str(path), str(patch)]) == 2
    assert path.read_bytes() == before
