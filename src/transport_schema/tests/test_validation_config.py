"""Regression coverage for validated offline robot-state default tolerances."""
from pathlib import Path

import pytest
import yaml

from backbone_contracts.errors import ConfigurationError
from backbone_contracts.validation.config import load_robot_state_validation_settings
from backbone_contracts.validation.robot_state_validator import StateContext
from backbone_contracts.resolution.trusted_sources import TrustedSources
from backbone_contracts.resolution.config import load_all_rules

ROOT = Path(__file__).resolve().parents[1]


def test_packaged_settings_are_applied_to_context_defaults():
    settings = load_robot_state_validation_settings()
    context = StateContext()
    assert settings.max_future_skew_s == context.max_future_skew_s == 2.0
    assert settings.stopped_linear_tolerance_mps == context.stopped_linear_tolerance_mps == 0.03
    assert settings.stopped_angular_tolerance_radps == context.stopped_angular_tolerance_radps == 0.05


def test_explicit_context_override_remains_available():
    ctx = StateContext(max_future_skew_s=1.0, stopped_linear_tolerance_mps=0.01)
    assert ctx.max_future_skew_s == 1.0
    assert ctx.stopped_linear_tolerance_mps == 0.01


def test_validation_config_rejects_invalid_numbers_and_unknown_fields(tmp_path):
    source = (ROOT / 'validation_config' / 'checks' / 'robot_state.yaml').read_text()
    for altered in (source.replace('max_future_skew_s: 2.0', 'max_future_skew_s: 2.0\n  max_future_skew_s: 3.0'),
                    source.replace('max_future_skew_s: 2.0', 'max_future_skew_s: -1.0'),
                    source.replace('max_future_skew_s: 2.0', 'max_future_skew_s: .nan'),
                    source.replace('max_future_skew_s: 2.0', 'max_future_skew_s: true'),
                    source + 'unexpected: true\n',
                    source.replace('stopped_linear_tolerance_mps: 0.03', 'stopped_linear_tolerance_mps: "unknown"')):
        path = tmp_path / 'validation.yaml'
        path.write_text(altered)
        with pytest.raises(ConfigurationError):
            load_robot_state_validation_settings(path)


def test_explicit_config_file_can_change_tolerances(tmp_path):
    cfg = (ROOT / 'validation_config' / 'checks' / 'robot_state.yaml').read_text()
    path = tmp_path / 'robot_state.yaml'
    path.write_text(cfg.replace('max_future_skew_s: 2.0', 'max_future_skew_s: 1.5'))
    assert load_robot_state_validation_settings(path).max_future_skew_s == 1.5


def test_sources_are_in_document_specific_layout():
    assert not (ROOT / 'resolution_config').exists()
    assert TrustedSources().bindings['ACTIVE_PROFILE_REVISION'] == ('REGISTRY_LOOKUP', 'profile_revision')
    for name in ('robot_profile', 'navigation_maps', 'semantic_zones',
                 'navigation_task', 'transport_task', 'inspection_task'):
        path = ROOT / 'resolution' / 'sources' / f'{name}.yaml'
        assert path.is_file()
        # Future catalog files are explicitly empty and not active.
        assert yaml.safe_load(path.read_text())['sources'] == {}


def test_empty_catalog_cannot_satisfy_active_robot_state_rules(tmp_path):
    config = tmp_path / 'empty.yaml'
    config.write_text('version: 1\nsources: {}\n')
    catalog = TrustedSources(sources_path=config)
    with pytest.raises(ConfigurationError, match='Source is not registered'):
        load_all_rules(trusted_sources=catalog)
