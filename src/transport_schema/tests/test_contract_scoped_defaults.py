"""New catalog layout must not silently enable resolution for future contracts."""
from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from backbone_contracts.errors import ConfigurationError
from backbone_contracts.resolution.trusted_sources import (
    TrustedSources, load_defaults_for_contract,
)

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIR = ROOT / 'resolution' / 'contracts'
# Regression expectations for shipped catalogs; not a runtime authorization list.
EXPECTED_DEFAULT_TYPES = frozenset({
    'robot_state', 'robot_profile', 'semantic_zones', 'navigation_maps',
    'navigation_task', 'transport_task', 'inspection_task',
    'capabilities', 'operating_context', 'environment_resource', 'verification_rule',
    'task', 'command', 'feedback', 'issue_policies', 'verification_policy',
    'evidence_record', 'composite_execution', 'spatial_registration',
})
FUTURE_TYPES = EXPECTED_DEFAULT_TYPES - {'robot_state'}


def test_every_registered_or_reserved_contract_has_defaults_catalog():
    names = {f.name for f in DEFAULT_DIR.iterdir() if f.is_dir() and (f / 'defaults.yaml').is_file()}
    assert names == EXPECTED_DEFAULT_TYPES
    assert not (ROOT / 'resolution_config').exists()
    state = load_defaults_for_contract('robot_state')
    assert state['document_type'] == 'robot_state'
    assert set(state['defaults']) == {
        'DEFAULT_STATUS_MESSAGE', 'ROBOT_STATUS_NOTE', 'UNKNOWN_FAULT_STATUS'
    }


@pytest.mark.parametrize('name', sorted(FUTURE_TYPES))
def test_future_contract_catalog_is_explicitly_empty_and_valid(name):
    doc = load_defaults_for_contract(name)
    assert doc['document_type'] == name
    assert doc['defaults'] == {}


@pytest.mark.parametrize('name', sorted(FUTURE_TYPES))
def test_future_catalog_cannot_activate_unreviewed_defaults(tmp_path, name):
    future = load_defaults_for_contract(name)
    future['defaults']['FAKE_LIMIT'] = {
        'method': 'CONSTANT', 'target_path': 'status_message', 'value': 'unreviewed'
    }
    file = tmp_path / f'{name}.yaml'
    file.write_text(yaml.safe_dump(future))
    with pytest.raises(ConfigurationError):
        load_defaults_for_contract(name, file)


def test_cross_contract_defaults_mismatch_is_rejected(tmp_path):
    for wrong_type in ('navigation_maps', 'robot_profile'):
        file = DEFAULT_DIR / wrong_type / 'defaults.yaml'
        with pytest.raises(ConfigurationError, match='mismatch'):
            load_defaults_for_contract('robot_state', file)
        with pytest.raises(ConfigurationError, match='mismatch'):
            TrustedSources(defaults_path=file)
    with pytest.raises(ConfigurationError, match='Unsupported'):
        load_defaults_for_contract('unregistered_document')


def test_missing_or_empty_robot_state_defaults_cannot_silently_disable_rules(tmp_path):
    src = load_defaults_for_contract('robot_state')
    src['defaults'] = {}
    path = tmp_path / 'robot_state.yaml'
    path.write_text(yaml.safe_dump(src))
    with pytest.raises(ConfigurationError):
        TrustedSources(defaults_path=path)


def test_duplicate_keys_rejected_in_per_contract_catalog(tmp_path):
    file = tmp_path / 'robot_state.yaml'
    file.write_text('version: 1\ndocument_type: robot_state\ndocument_type: robot_state\ndefaults: {}\n')
    with pytest.raises(ConfigurationError, match='Duplicate YAML key'):
        TrustedSources(defaults_path=file)


def test_defaults_availability_comes_from_packaged_files(monkeypatch, tmp_path):
    """An allowed identifier without a packaged YAML file is unsupported."""
    from backbone_contracts.resolution import trusted_sources

    original_files = trusted_sources.resources.files
    empty_catalog = tmp_path / 'defaults'
    empty_catalog.mkdir()
    (tmp_path / 'contracts').mkdir()

    def packages(package):
        if package == 'resolution':
            return tmp_path
        return original_files(package)

    monkeypatch.setattr(trusted_sources.resources, 'files', packages)
    with pytest.raises(ConfigurationError, match='Unsupported defaults document type'):
        load_defaults_for_contract('robot_state')


@pytest.mark.parametrize('invalid_type', ['../robot_state', 'robot/state', '', 'Robot State', None])
def test_defaults_document_type_rejects_invalid_identifiers(invalid_type):
    with pytest.raises(ConfigurationError, match='Unsupported defaults document type'):
        load_defaults_for_contract(invalid_type)
