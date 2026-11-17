"""Offline document lifecycle applies to every registered CLI contract family."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from backbone_contracts.cli import main

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('family,fixture,field', [
    ('robot_state', 'robot_states/robot_state.husky_fixed.json', 'status_message'),
    ('robot_profile', 'robot_profiles/husky_01_profile.json', '/identity/model'),
    ('capabilities', 'capabilities/husky_01_capabilities.json',
     '/capability_profiles/navigation/description'),
    ('operating_context', 'operating_contexts/husky_01_operating_context.json',
     '/profile_revision'),
    ('semantic_zones', 'semantic_zones/semantic_zones.json', '/bim_context/model_ref'),
    ('environment_resource', 'environment_resources/env_lab.json', '/notes'),
    ('verification_rule', 'verification_rules/inspection_verification_rule.json',
     '/description'),
])
def test_full_lifecycle_per_family(family, fixture, field, tmp_path, capsys):
    source = tmp_path / 'draft.json'
    shutil.copyfile(ROOT / 'examples' / fixture, source)
    original = source.read_bytes()

    # Save a validated independent draft and reject silent overwriting. #
    copy = tmp_path / 'copy.json'
    assert main(['save', family, str(source), str(copy)]) == 0
    capsys.readouterr()
    assert copy.read_bytes() == original
    assert main(['save', family, str(source), str(copy)]) == 2
    capsys.readouterr()

    # Every in-place edit saves the exact original bytes before replacement. #
    assert main(['set', family, str(source), field, 'offline_edited', '--string']) == 0
    capsys.readouterr()
    assert source.read_bytes() != original
    assert main(['snapshots', family, str(source)]) == 0
    records = json.loads(capsys.readouterr().out)['snapshots']
    assert len(records) == 1
    snapshot_id = records[0]['snapshot_id']
    assert records[0]['contract_type'] == family

    assert main(['restore', family, str(source), snapshot_id]) == 0
    capsys.readouterr()
    assert json.loads(source.read_text()) == json.loads(original)
    assert main(['snapshots', family, str(source)]) == 0
    assert len(json.loads(capsys.readouterr().out)['snapshots']) == 2


def test_corrupted_snapshot_never_restores(tmp_path, capsys):
    source = tmp_path / 'state.json'
    shutil.copyfile(ROOT / 'examples' / 'robot_states' / 'robot_state.husky_fixed.json', source)
    assert main(['snapshot', 'robot_state', str(source)]) == 0
    snapshot_id = json.loads(capsys.readouterr().out)['snapshot_id']
    source_before = source.read_bytes()
    archived = source.with_name(source.name + '.snapshots') / (snapshot_id + '.json')
    archived.chmod(0o600)
    archived.write_text('{"fake": true}')
    assert main(['restore', 'robot_state', str(source), snapshot_id]) == 2
    assert 'digest mismatch' in capsys.readouterr().err
    assert source.read_bytes() == source_before


def test_invalid_edit_does_not_create_snapshot(tmp_path, capsys):
    source = tmp_path / 'state.json'
    shutil.copyfile(ROOT / 'examples' / 'robot_states' / 'robot_state.husky_fixed.json', source)
    before = source.read_bytes()
    assert main(['set', 'robot_state', str(source), 'robot_id', '', '--string']) == 2
    capsys.readouterr()
    assert source.read_bytes() == before
    assert not source.with_name(source.name + '.snapshots').exists()


def test_immutable_registry_target_rejected(tmp_path, capsys):
    source = tmp_path / 'state.json'
    shutil.copyfile(ROOT / 'examples' / 'robot_states' / 'robot_state.husky_fixed.json', source)
    destination = tmp_path / 'robot_profile' / 'id' / 'rev.json'
    assert main(['save', 'robot_state', str(source), str(destination)]) == 2
    capsys.readouterr()
    assert not destination.exists()


def test_save_overwrite_creates_backup_and_restore_to_new_output(tmp_path, capsys):
    source = tmp_path / 'profile.json'
    shutil.copyfile(ROOT / 'examples' / 'robot_profiles' / 'husky_01_profile.json', source)
    initial = source.read_bytes()
    saved = tmp_path / 'saved.json'
    assert main(['save', 'robot_profile', str(source), str(saved)]) == 0
    capsys.readouterr()
    assert main(['set', 'robot_profile', str(source), '/identity/model',
                 'Husky_edited', '--string']) == 0
    capsys.readouterr()
    assert main(['save', 'robot_profile', str(source), str(saved), '--overwrite']) == 0
    capsys.readouterr()
    assert json.loads(saved.read_text())['identity']['model'] == 'Husky_edited'
    assert main(['snapshots', 'robot_profile', str(saved)]) == 0
    snapshot_id = json.loads(capsys.readouterr().out)['snapshots'][0]['snapshot_id']
    restored = tmp_path / 'restored.json'
    assert main(['restore', 'robot_profile', str(saved), snapshot_id,
                 '--output', str(restored)]) == 0
    capsys.readouterr()
    assert json.loads(restored.read_text()) == json.loads(initial)
    assert json.loads(saved.read_text())['identity']['model'] == 'Husky_edited'


def test_robot_state_delete_and_patch_backup(tmp_path, capsys):
    source = tmp_path / 'state.json'
    shutil.copyfile(ROOT / 'examples' / 'robot_states' / 'robot_state.husky_fixed.json', source)
    assert main(['delete', 'robot_state', str(source), 'status_message']) == 0
    capsys.readouterr()
    assert 'status_message' not in json.loads(source.read_text())
    patch = tmp_path / 'edit.patch.json'
    patch.write_text(json.dumps([{'op': 'add', 'path': '/status_message',
                                  'value': 'offline patch'}]))
    assert main(['patch', 'robot_state', str(source), str(patch)]) == 0
    capsys.readouterr()
    assert json.loads(source.read_text())['status_message'] == 'offline patch'
    assert main(['snapshots', 'robot_state', str(source)]) == 0
    assert len(json.loads(capsys.readouterr().out)['snapshots']) == 2


def test_restore_valid_snapshot_over_damaged_current_file(tmp_path, capsys):
    source = tmp_path / 'broken.json'
    shutil.copyfile(ROOT / 'examples' / 'robot_states' / 'robot_state.husky_fixed.json', source)
    expected = json.loads(source.read_text())
    assert main(['snapshot', 'robot_state', str(source)]) == 0
    snapshot_id = json.loads(capsys.readouterr().out)['snapshot_id']
    source.write_text('{broken JSON')
    assert main(['restore', 'robot_state', str(source), snapshot_id]) == 0
    capsys.readouterr()
    assert json.loads(source.read_text()) == expected
    assert main(['snapshots', 'robot_state', str(source)]) == 0
    assert len(json.loads(capsys.readouterr().out)['snapshots']) == 2
