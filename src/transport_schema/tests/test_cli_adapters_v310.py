"""Dedicated family CLI adapters reuse shared editing without old dispatch paths."""
from __future__ import annotations

import inspect
import json
import shutil
from pathlib import Path

import pytest

from backbone_contracts.cli import build_parser, main
from backbone_contracts.cli_contracts import CONTRACT_HANDLERS
from backbone_contracts.cli_contracts.schema_documents import SchemaDocumentCliHandler
from backbone_contracts.storage.contract_catalog import CONTRACT_TYPES

ROOT = Path(__file__).resolve().parents[1] / 'examples'


@pytest.mark.parametrize('family', sorted(CONTRACT_TYPES))
def test_each_domain_has_its_own_cli_adapter(family):
    handler = CONTRACT_HANDLERS[family]
    assert type(handler).__module__ == 'backbone_contracts.cli_contracts.' + family
    assert handler.contract_type == family
    assert isinstance(handler, SchemaDocumentCliHandler)
    assert handler.model_cls is CONTRACT_TYPES[family][0]
    assert callable(handler.resolve_candidates)
    assert inspect.isabstract(SchemaDocumentCliHandler)


def test_robot_state_still_uses_specialized_handler():
    handler = CONTRACT_HANDLERS['robot_state']
    assert type(handler).__module__ == 'backbone_contracts.cli_contracts.robot_state'
    assert not isinstance(handler, SchemaDocumentCliHandler)
    assert set(CONTRACT_HANDLERS) == set(CONTRACT_TYPES) | {'robot_state'}


def test_domain_resolution_arguments_only_on_relevant_commands():
    parser = build_parser()
    assert parser.parse_args(['resolve', 'semantic_zones', 'zones.json',
                              '--zone-ref', 'ZONE']).zone_ref == 'ZONE'
    assert parser.parse_args(['resolve', 'environment_resource', 'env.json',
                              '--asset-ref', 'occupancy_2d']).asset_ref == 'occupancy_2d'
    assert parser.parse_args(['patch', 'robot_state', 'state.json',
                              'operations.json']).patch_file.name == 'operations.json'


@pytest.mark.parametrize('family,path,field', [
    ('robot_state', 'robot_states/robot_state.husky_fixed.json', 'robot_id'),
    ('robot_profile', 'robot_profiles/husky_01_profile.json', '/robot_id'),
    ('capabilities', 'capabilities/husky_01_capabilities.json', '/robot_id'),
    ('operating_context', 'operating_contexts/husky_01_operating_context.json', '/robot_id'),
    ('semantic_zones', 'semantic_zones/semantic_zones.json', '/schema_version'),
    ('environment_resource', 'environment_resources/env_lab.json', '/environment_id'),
    ('verification_rule', 'verification_rules/inspection_verification_rule.json', '/task_type'),
])
def test_all_handlers_read_schema_valid_examples(family, path, field, capsys):
    source = ROOT / path
    assert main(['get', family, str(source), field]) == 0
    assert capsys.readouterr().out.strip()


def test_profile_domain_resolution_after_refactor(capsys):
    source = ROOT / 'robot_profiles' / 'husky_01_profile.json'
    assert main(['resolve', 'robot_profile', str(source)]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output['candidates']['robot_id'] == 'husky_01'
    assert output['runtime_admission'] == 'NOT_ASSESSED'


def test_environment_resolution_retains_exact_resource_reference(capsys):
    source = ROOT / 'environment_resources' / 'env_lab.json'
    assert main(['resolve', 'environment_resource', str(source),
                 '--asset-ref', 'occupancy_2d']) == 0
    output = json.loads(capsys.readouterr().out)
    assert output['candidates']['resource_ref'] == {
        'environment_ref': 'ENV_LAB', 'asset_ref': 'occupancy_2d'}


def test_handler_patch_saves_previous_bytes(tmp_path, capsys):
    original = ROOT / 'robot_profiles' / 'husky_01_profile.json'
    target = tmp_path / 'profile.json'
    shutil.copyfile(original, target)
    patch_file = tmp_path / 'patch.json'
    patch_file.write_text(json.dumps([{'op': 'replace', 'path': '/identity/model',
                                       'value': 'Edited offline model'}]))
    assert main(['patch', 'robot_profile', str(target), str(patch_file)]) == 0
    capsys.readouterr()
    assert json.loads(target.read_text())['identity']['model'] == 'Edited offline model'
    assert main(['snapshots', 'robot_profile', str(target)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert len(result['snapshots']) == 1
    assert main(['restore', 'robot_profile', str(target),
                 result['snapshots'][0]['snapshot_id']]) == 0
    capsys.readouterr()
    assert json.loads(target.read_text()) == json.loads(original.read_text())
