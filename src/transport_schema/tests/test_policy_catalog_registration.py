"""Fail-closed, manifest-based packaged policy mode registration."""
from __future__ import annotations

from types import MappingProxyType, SimpleNamespace
import yaml
import pytest

from backbone_contracts.errors import ConfigurationError
from backbone_contracts.resolution import PolicySelection, ResolutionEngine
from backbone_contracts.resolution import config
from backbone_contracts.resolution.consistency import ResolutionConsistencyChecker
from backbone_contracts.schema_registry import SchemaRegistry


def test_catalog_drives_modes_engine_and_consistency():
    modules = config.registered_policy_modules()
    assert dict(modules) == {
        'STRICT': 'strict', 'ASSISTED': 'assisted', 'FLEXIBLE': 'flexible'
    }
    with pytest.raises(TypeError):
        modules['EXPERIMENTAL'] = 'experimental'
    policies = config.load_registered_policies()
    assert set(policies) == set(modules)
    assert all(mode == policy.mode for mode, policy in policies.items())
    assert set(ResolutionEngine( document_type='robot_state').policies) == set(modules)
    assert ResolutionConsistencyChecker().check().valid


def test_unlisted_policy_yaml_does_not_register_new_mode(tmp_path):
    proposed = {
        'version': 1, 'policy_id': 'experimental', 'mode': 'EXPERIMENTAL',
        'allowed_actions': ['REQUEST_SOURCE'], 'allowed_methods': [],
    }
    # The format is valid, but the MODE is not registered by the packaged catalog.
    assert not SchemaRegistry().validate_errors(proposed, 'resolution_policy.schema.json')
    policy_path = tmp_path / 'experimental.yaml'
    policy_path.write_text(yaml.safe_dump(proposed), encoding='utf-8')
    with pytest.raises(ConfigurationError, match='Invalid mode'):
        config.load_policy(policy_path)
    with pytest.raises(ConfigurationError, match='Unknown default resolution mode'):
        PolicySelection('EXPERIMENTAL', document_type='robot_state')
    with pytest.raises(ConfigurationError, match='Invalid field policy selection'):
        PolicySelection('STRICT', {'status_message': 'EXPERIMENTAL'}, document_type='robot_state')


def test_unlisted_packaged_policy_file_not_implicitly_enabled(monkeypatch, tmp_path):
    proposed = {
        'version': 1, 'policy_id': 'extra', 'mode': 'ASSISTED',
        'allowed_actions': ['REQUEST_SOURCE'], 'allowed_methods': [],
    }
    (tmp_path / 'extra.yaml').write_text(yaml.safe_dump(proposed), encoding='utf-8')
    old_files = config.resources.files
    monkeypatch.setattr(config, 'resources', SimpleNamespace(files=lambda package:
        tmp_path if package == 'resolution' else old_files(package)))
    with pytest.raises(ConfigurationError, match='Unregistered packaged policy module'):
        config.load_policy('extra')


def test_registered_module_identity_mismatch_is_rejected(monkeypatch):
    original = config.load_policy

    def mismatched(module):
        policy = original(module)
        if module == 'strict':
            return config.ResolutionPolicy('ASSISTED', policy.policy_id,
                                           policy.allowed_actions, policy.allowed_methods)
        return policy

    monkeypatch.setattr(config, 'load_policy', mismatched)
    with pytest.raises(ConfigurationError, match='declares ASSISTED, expected STRICT'):
        config.load_registered_policies()


def test_consistency_diagnoses_missing_registered_policy():
    selected = [config.load_policy('strict'), config.load_policy('assisted')]
    report = ResolutionConsistencyChecker(policies=selected).check()
    assert 'POLICY.MISSING_MODE' in {issue.code for issue in report.errors}


def test_catalog_requires_packaged_strict_and_assisted(monkeypatch, tmp_path):
    catalog = tmp_path / 'policies' / 'catalog.yaml'
    catalog.parent.mkdir(parents=True, exist_ok=True)
    catalog.write_text('version: 1\nmodes:\n  STRICT: strict\n  EXPERIMENTAL: other\n', encoding='utf-8')
    old_files = config.resources.files
    monkeypatch.setattr(config, 'resources', SimpleNamespace(files=lambda package:
        tmp_path if package == 'resolution' else old_files(package)))
    config.registered_policy_modules.cache_clear()
    try:
        with pytest.raises(ConfigurationError, match='ASSISTED and STRICT'):
            config.registered_policy_modules()
    finally:
        config.registered_policy_modules.cache_clear()


def test_unsupported_rules_type_is_checked_before_sources():
    with pytest.raises(ConfigurationError, match='Unsupported rules document type: transport_task'):
        config.load_all_rules('transport_task')
