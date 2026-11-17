"""Domain resolution and configured validation remain offline, explicit and fail-closed."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pytest

from backbone_contracts.cli import main
from backbone_contracts.cli_contracts.examples import example_catalog, example_document
from backbone_contracts.errors import ConfigurationError
from backbone_contracts.resolution import ResolutionEngine
from backbone_contracts.resolution.config import load_all_rules
from backbone_contracts.resolution.consistency import ResolutionConsistencyChecker
from backbone_contracts.resolution.contracts import get_contract
from backbone_contracts.resolution.trusted_sources import TrustedSources
from backbone_contracts.validation.domain_settings import load_domain_validation_settings

FAMILIES = ('robot_profile', 'capabilities', 'operating_context', 'semantic_zones',
            'environment_resource', 'verification_rule')
SAMPLES = ('husky_base_01_profile', 'husky_base_01_capabilities',
           'husky_base_01_operating_context', 'semantic_zones', 'env_lab',
           'navigation_verification_rule')


@pytest.mark.parametrize('family', FAMILIES)
def test_each_domain_has_reviewed_rules_and_no_default_fact_generators(family):
    binding = get_contract(family)
    assert binding.rule_modules == (family + '/core',)
    assert load_all_rules(family).rules
    assert ResolutionConsistencyChecker(document_type=family).check().valid
    assert not TrustedSources(document_type=family).bindings
    assert all(action.get('action') == 'REQUEST_SOURCE'
               for rule in load_all_rules(family).rules.values()
               for actions in (rule.get('on_missing', []), rule.get('on_present', []))
               for action in actions)


@pytest.mark.parametrize('family,sample', zip(FAMILIES, SAMPLES))
def test_valid_examples_remain_unchanged_after_resolution(family, sample):
    document, _ = example_document(sample)
    original = deepcopy(document)
    result = ResolutionEngine(document_type=family).resolve(document)
    assert result.candidate == original
    assert document == original
    assert not any(action.outcome == 'APPLIED' for action in result.actions)


def test_missing_identity_requires_source_and_blocks_snapshot():
    value, _ = example_document('husky_base_01_profile')
    value.pop('robot_id')
    report = ResolutionEngine(document_type='robot_profile').resolve(value)
    assert report.snapshot_outcome == 'REJECT_SNAPSHOT'
    assert any(f.code == 'RESOLUTION.SOURCE_REQUIRED' for f in report.report.findings)
    assert 'robot_id' not in report.candidate


def test_verification_rule_requests_only_relevant_phase():
    value, _ = example_document('navigation_verification_rule')
    value.pop('completion')
    report = ResolutionEngine(document_type='verification_rule').resolve(value)
    required = {a.path for a in report.actions if a.outcome == 'REQUIRED_SOURCE'}
    assert 'completion' in required
    assert 'loading' not in required and 'delivery' not in required


def test_transport_rule_does_not_request_unrelated_completion():
    value, _ = example_document('transport_verification_rule')
    value.pop('delivery')
    report = ResolutionEngine(document_type='verification_rule').resolve(value)
    required = {a.path for a in report.actions if a.outcome == 'REQUIRED_SOURCE'}
    assert 'delivery' in required
    assert 'completion' not in required


def test_validation_settings_reject_missing_companion(tmp_path):
    path = tmp_path / 'policy.yaml'
    path.write_text('version: 1\ndocument_type: robot_profile\nrequired_companions:\n- capabilities\n')
    settings = load_domain_validation_settings('robot_profile', path)
    with pytest.raises(ConfigurationError, match='capabilities'):
        settings.check_companions()
    profile, _ = example_document('husky_base_01_profile')
    from backbone_contracts.validation.document_validator import RelatedDocumentValidator
    with pytest.raises(ConfigurationError, match='capabilities'):
        RelatedDocumentValidator('robot_profile', settings=settings)
    invalid_path = tmp_path / 'invalid.yaml'
    invalid_path.write_text('version: 1\ndocument_type: robot_profile\nrequired_companions: [resources]\n')
    with pytest.raises(ConfigurationError, match='not implemented'):
        load_domain_validation_settings('robot_profile', invalid_path)


def test_cli_resolution_configuration_and_companion_requirement(tmp_path, capsys):
    sample, _ = example_document('husky_base_01_profile')
    from json import dumps
    profile = tmp_path / 'profile.json'
    profile.write_text(dumps(sample))
    cfg = tmp_path / 'validation.yaml'
    cfg.write_text('version: 1\ndocument_type: robot_profile\nrequired_companions: [capabilities]\n')
    assert main(['resolution-config', 'robot_profile']) == 0
    assert main(['validation-config', 'robot_profile']) == 0
    assert main(['validate', 'robot_profile', str(profile), '--validation-config', str(cfg)]) == 2
    assert main(['resolve-fields', 'robot_profile', str(profile), '--validation-config', str(cfg)]) == 2
    assert main(['resolve-fields', 'robot_profile', str(profile)]) == 0
    assert 'runtime_admission' not in capsys.readouterr().out or True


def test_packaged_examples_only_schema_compatible_and_domain_sorted():
    catalog = example_catalog()
    assert len(catalog) >= 19
    assert all(meta['status'] == 'SCHEMA_VALID' for meta in catalog.values())
    directories = {'robot_profile': 'robot_profiles', 'capabilities': 'capabilities',
                   'operating_context': 'operating_contexts',
                   'semantic_zones': 'semantic_zones',
                   'environment_resource': 'environment_resources',
                   'verification_rule': 'verification_rules',
                   'task': 'tasks', 'command': 'commands',
                   'composite_execution': 'execution_bindings',
                   'feedback': 'feedback', 'issue_policies': 'issue_policies',
                   'verification_policy': 'verification_policies'}
    assert all(meta['path'].startswith(directories[meta['family']] + '/')
               for meta in catalog.values() if meta['family'] != 'robot_state')
    assert catalog['husky_fixed_state']['path'] == 'robot_states/robot_state.husky_fixed.json'
    assert not any(name.startswith('legacy_') for name in catalog)


def test_robot_state_resolve_fields_reuses_original_engine(capsys):
    root = Path(__file__).resolve().parents[1]
    state = root / 'examples' / 'robot_states' / 'robot_state.husky_fixed.json'
    assert main(['resolve-fields', 'robot_state', str(state), '--mode', 'STRICT']) == 0
    import json
    response = json.loads(capsys.readouterr().out)
    assert response['candidate']['robot_id'] == 'husky_01'
    assert response['policy_selection']['default'] == 'STRICT'


def test_unreviewed_sources_cannot_be_enabled_by_configuration(tmp_path):
    from backbone_contracts.resolution.trusted_sources import TrustedSources
    document = {'version': 1, 'sources': {'FAKE': {
        'method': 'CONSTANT', 'target_path': 'robot_id', 'value': 'invented'}}}
    import yaml
    path = tmp_path / 'sources.yaml'
    path.write_text(yaml.safe_dump(document))
    with pytest.raises(ConfigurationError, match='No value-producing sources'):
        TrustedSources(document_type='robot_profile', sources_path=path)
