"""YAML-configured source instances with fixed Python providers."""
from pathlib import Path
from backbone_contracts.resolution.config import load_all_rules
from backbone_contracts.resolution.trusted_sources import METHODS, TrustedSources
from backbone_contracts.resolution.consistency import ResolutionConsistencyChecker

ROOT = Path(__file__).resolve().parents[1]


def test_packaged_validated_resolution_catalogs():
    assert (ROOT / 'resolution' / 'sources' / 'robot_state.yaml').is_file()
    assert (ROOT / 'resolution' / 'contracts' / 'robot_state' / 'defaults.yaml').is_file()
    assert (ROOT / 'schema' / 'resolution' / 'resolution_sources.schema.json').is_file()
    assert (ROOT / 'schema' / 'resolution' / 'resolution_defaults.schema.json').is_file()
    assert METHODS == {'REGISTRY_LOOKUP', 'FILE_LOOKUP', 'TEMPLATE', 'CONSTANT', 'ENUM_DEFAULT'}
    assert TrustedSources().bindings == {
        'ACTIVE_PROFILE_REVISION': ('REGISTRY_LOOKUP', 'profile_revision'),
        'FILE_STATUS_MESSAGE': ('FILE_LOOKUP', 'status_message'),
        'ROBOT_STATUS_NOTE': ('TEMPLATE', 'status_message'),
        'DEFAULT_STATUS_MESSAGE': ('CONSTANT', 'status_message'),
        'UNKNOWN_FAULT_STATUS': ('ENUM_DEFAULT', 'faults.status'),
    }


def test_only_registered_profile_lookup_is_enabled():
    provider = TrustedSources()
    assert provider.supports('ACTIVE_PROFILE_REVISION', 'REGISTRY_LOOKUP', 'profile_revision')
    assert not provider.supports('ACTIVE_PROFILE_REVISION', 'REGISTRY_LOOKUP', 'robot_id')
    assert provider.supports('FILE_STATUS_MESSAGE', 'FILE_LOOKUP', 'status_message')
    assert not provider.supports('FILE_STATUS_MESSAGE', 'FILE_LOOKUP', 'subsystems.mobile_base.velocity')


def test_fixed_sources_consistent_with_rules_and_schema():
    report = ResolutionConsistencyChecker(rules=load_all_rules()).check()
    assert report.valid, report.errors
