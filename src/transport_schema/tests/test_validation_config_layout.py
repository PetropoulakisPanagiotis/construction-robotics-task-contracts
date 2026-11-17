"""Packaged validation defaults remain usable after separating check and companion YAMLs."""
from importlib import resources
from pathlib import Path

import pytest

from backbone_contracts.storage.contract_catalog import CONTRACT_TYPES
from backbone_contracts.validation.config import load_robot_state_validation_document
from backbone_contracts.validation.domain_settings import load_domain_validation_settings


ROOT = Path(__file__).resolve().parents[1]


def test_check_defaults_are_packaged_in_dedicated_package():
    document = load_robot_state_validation_document()
    assert document['contract'] == 'robot_state'
    assert document['mathematical_checks']
    assert resources.files('validation_config.checks').joinpath('robot_state.yaml').is_file()
    assert (ROOT / 'validation_config' / 'checks' / 'robot_state.yaml').is_file()
    assert not (ROOT / 'validation_config' / 'robot_state.yaml').exists()


@pytest.mark.parametrize('document_type', sorted(CONTRACT_TYPES))
def test_every_packaged_companion_default_loads(document_type):
    settings = load_domain_validation_settings(document_type)
    assert settings.document_type == document_type
    assert resources.files('validation_config.companions').joinpath(document_type + '.yaml').is_file()
    assert (ROOT / 'validation_config' / 'companions' / (document_type + '.yaml')).is_file()
    assert not (ROOT / 'validation_config' / (document_type + '.yaml')).exists()


@pytest.mark.parametrize('document_type', (
    'capabilities', 'environment_resource', 'operating_context',
    'robot_profile', 'semantic_zones', 'verification_rule',
))
def test_cross_file_companion_variants_remain_loadable(document_type):
    config = ROOT / 'validation_config' / 'companions' / (document_type + '.cross_file.yaml')
    settings = load_domain_validation_settings(document_type, config)
    assert settings.required_companions

