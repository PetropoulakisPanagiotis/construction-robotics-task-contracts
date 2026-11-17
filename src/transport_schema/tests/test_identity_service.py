"""Creation-only API and explicit separation from resolution."""
from __future__ import annotations

import json
from pathlib import Path
from uuid import UUID

import pytest

from backbone_contracts import IdentityService
from backbone_contracts.cli import main
from backbone_contracts.errors import ConfigurationError
from backbone_contracts.resolution.config import load_policy, load_rules
from backbone_contracts.resolution.trusted_sources import TrustedSources, METHODS
from backbone_contracts.storage.registry_paths import RegistryPaths


def test_service_reserves_new_id_independently_of_resolution_policy(tmp_path):
    for mode in ('strict', 'assisted', 'flexible'):
        assert 'UUID4' not in load_policy(mode).allowed_methods
    service = IdentityService(tmp_path)
    ids = [service.allocate_new(kind) for kind in ('task', 'command', 'execution')]
    for kind, ident in zip(('task', 'command', 'execution'), ids):
        assert UUID(ident).version == 4
        assert (RegistryPaths(tmp_path).allocated_ids(kind)/f'{ident}.json').is_file()
        assert json.loads((RegistryPaths(tmp_path).allocated_ids(kind)/f'{ident}.json').read_text()) == {'kind':kind, 'id':ident}


def test_repeated_new_creation_is_not_logically_idempotent(tmp_path):
    """Caller must reuse a returned ID on a retry; service cannot infer logical identity."""
    service = IdentityService(tmp_path)
    first = service.allocate_new('command')
    assert (RegistryPaths(tmp_path).allocated_ids('command') / f'{first}.json').exists()
    # A retransmission reuses first; calling again explicitly means another entity.
    retransmitted_command_id = first
    assert retransmitted_command_id == first
    new = service.allocate_new('command')
    assert new != first
    assert len(list(RegistryPaths(tmp_path).allocated_ids('command').glob('*.json'))) == 2


@pytest.mark.parametrize('kind', ['robot', 'profile', 'state', '', '../task', 42, None])
def test_unsupported_identity_kind_rejected_before_file_creation(tmp_path, kind):
    service = IdentityService(tmp_path)
    with pytest.raises(ValueError):
        service.allocate_new(kind)
    assert not (tmp_path/'registry'/'allocated_ids').exists()


def test_trusted_sources_have_no_id_creation_method(tmp_path):
    assert not hasattr(TrustedSources(), 'create_identifier')
    assert 'UUID4' not in METHODS
    with pytest.raises(ConfigurationError):
        TrustedSources().resolve(source_id='NEW_RECORD_ID', method='UUID4',
                                 target_path='robot_id', doc={}, registry_root=tmp_path)


def test_reject_uuid4_in_policy_and_field_rule(tmp_path):
    policy = tmp_path / 'policy.yaml'
    policy.write_text("""version: 1
policy_id: invalid
mode: STRICT
allowed_actions: [REQUEST_SOURCE]
allowed_methods: [UUID4]
""")
    with pytest.raises(ConfigurationError):
        load_policy(policy)
    rule = tmp_path / 'rule.yaml'
    rule.write_text("""version: 2
document_type: robot_state
schema_name: robot_state.schema.json
rules:
  robot_id:
    on_missing: [{method: UUID4, source: NEW_RECORD_ID}]
""")
    with pytest.raises(ConfigurationError):
        load_rules(rule)


def test_cli_new_id_has_no_mode_and_preserves_local_registration(tmp_path,capsys):
    assert main(['new-id', 'execution', '--registry-root', str(tmp_path)]) == 0
    ident = capsys.readouterr().out.strip()
    assert UUID(ident).version == 4
    assert (RegistryPaths(tmp_path).allocated_ids('execution')/f'{ident}.json').exists()
    with pytest.raises(SystemExit) as exc:
        main(['new-id', 'execution', '--registry-root', str(tmp_path), '--mode', 'STRICT'])
    assert exc.value.code == 2
    assert len(list(RegistryPaths(tmp_path).allocated_ids('execution').glob('*.json'))) == 1
