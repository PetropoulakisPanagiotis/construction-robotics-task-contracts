"""Breaking generic CLI: contract type required; no legacy executable or fake future APIs."""
from __future__ import annotations

import json
import sys
try:
    import tomllib
except ModuleNotFoundError:
    import tomli as tomllib
from pathlib import Path
from uuid import UUID

import pytest

from backbone_contracts.cli import build_parser, main
from backbone_contracts.cli_contracts import CONTRACT_HANDLERS
from backbone_contracts.storage.contract_catalog import CONTRACT_TYPES

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'examples' / 'robot_states' / 'robot_state.husky_fixed.json'


def test_only_implemented_contracts_are_registered():
    assert set(CONTRACT_HANDLERS) == {'robot_state'} | set(CONTRACT_TYPES)
    metadata = tomllib.loads((ROOT.parents[1] / 'pyproject.toml').read_text())
    assert metadata['project']['name'] == 'backbone-contracts'
    assert metadata['project']['scripts'] == {'backbone-contract': 'backbone_contracts.cli:main'}
    assert 'robot-state-contract' not in metadata['project']['scripts']
    assert 'backbone_contracts.cli_contracts' in metadata['tool']['setuptools']['packages']


def test_new_validate_command_reports_valid_snapshot(capsys):
    assert main(['validate', 'robot_state', str(FIXTURE)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report['snapshot_outcome'] == 'VALID_SNAPSHOT'


def test_new_resolve_and_policy_selection(capsys):
    assert main(['resolve', 'robot_state', str(FIXTURE), '--mode', 'STRICT']) == 0
    report = json.loads(capsys.readouterr().out)
    assert report['policy_selection']['default'] == 'STRICT'


def test_generic_cli_get_set_output_and_validation(tmp_path, capsys):
    output = tmp_path / 'output.json'
    assert main(['get', 'robot_state', str(FIXTURE), 'robot_id']) == 0
    assert capsys.readouterr().out.strip() == 'husky_01'
    assert main(['get', 'robot_state', str(FIXTURE), 'robot_id', '--json']) == 0
    assert json.loads(capsys.readouterr().out) == 'husky_01'
    assert main(['set', 'robot_state', str(FIXTURE), 'status_message', 'offline test',
                 '--string', '--output', str(output)]) == 0
    capsys.readouterr()
    assert json.loads(output.read_text())['status_message'] == 'offline test'
    assert main(['validate', 'robot_state', str(output)]) == 0
    assert json.loads(capsys.readouterr().out)['valid']
    # Invalid edit cannot damage a source file or create an output.
    invalid = tmp_path / 'invalid.json'
    assert main(['set', 'robot_state', str(FIXTURE), 'robot_id', '',
                 '--string', '--output', str(invalid)]) == 2
    assert not invalid.exists()


def test_new_id_is_generic_and_still_only_reserves_an_identifier(tmp_path, capsys):
    assert main(['new-id', 'task', '--registry-root', str(tmp_path)]) == 0
    assert UUID(capsys.readouterr().out.strip()).version == 4


@pytest.mark.parametrize('args', [
    ['validate', str(FIXTURE)],  # old positional shape removed
    ['resolve', str(FIXTURE)],
    ['get', str(FIXTURE), 'robot_id'],
    ['set', str(FIXTURE), 'status_message', 'x'],
    ['validate', 'transport_task', str(FIXTURE)],
    ['resolve', 'transport_task', str(FIXTURE)],
    ['register', 'task', str(FIXTURE)],
    ['list', 'tasks'],
    ['get', 'task', 'transport_001', '--revision', '1'],
])
def test_legacy_shapes_and_unimplemented_commands_are_rejected(args):
    with pytest.raises(SystemExit) as raised:
        main(args)
    assert raised.value.code == 2


def test_help_exposes_general_command_and_contract_names(capsys):
    with pytest.raises(SystemExit) as raised:
        main(['--help'])
    assert raised.value.code == 0
    assert 'backbone-contract' in capsys.readouterr().out
    with pytest.raises(SystemExit) as raised:
        main(['validate', '--help'])
    assert raised.value.code == 0
    assert 'robot_state' in capsys.readouterr().out
    assert build_parser().prog == 'backbone-contract'


def test_main_handles_invalid_json_as_error_not_traceback(tmp_path, capsys):
    path = tmp_path / 'bad.json'
    path.write_text('{"robot_id": 1, "robot_id": 2}')
    assert main(['validate', 'robot_state', str(path)]) == 2
    assert 'ERROR:' in capsys.readouterr().err


def test_no_invented_operational_safety_or_task_registration():
    # Task revisions may be registered offline; no execution admission is granted. #
    assert 'register' in build_parser()._subparsers._group_actions[0].choices
    assert 'task' in build_parser()._subparsers._group_actions[0].choices['register']._subparsers._group_actions[0].choices
    assert 'list' not in build_parser()._subparsers._group_actions[0].choices
