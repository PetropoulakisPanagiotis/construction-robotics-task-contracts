"""Packaged rule modules are the authority; manifest documents producer ownership."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from backbone_contracts.errors import ConfigurationError
from backbone_contracts.resolution.contracts.manifest import (
    load_packaged_manifest, packaged_rule_permissions,
)
from backbone_contracts.resolution.contracts.robot_state import ROBOT_STATE
from backbone_contracts.resolution.consistency import ResolutionConsistencyChecker
from backbone_contracts.resolution.config import load_all_rules
from backbone_contracts.schema_registry import SchemaRegistry

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / 'resolution' / 'contracts' / 'robot_state' / 'manifest.yaml'


def test_manifest_contains_only_module_selection_and_producer_reviews():
    manifest = load_packaged_manifest('robot_state', 'robot_state.schema.json')
    document = yaml.safe_load(MANIFEST.read_text())
    assert set(document) == {
        'version', 'document_type', 'schema_name', 'rule_modules', 'reviewed_inputs'
    }
    assert not hasattr(manifest, 'allowed_paths')
    assert not hasattr(manifest, 'unknown_status_paths')
    assert manifest.rule_modules == tuple(document['rule_modules'])
    assert dict(manifest.reviewed_inputs) == document['reviewed_inputs']
    assert dict(ROBOT_STATE.reviewed_inputs) == dict(manifest.reviewed_inputs)


def test_rule_targets_and_unknown_permissions_derived_from_packaged_yaml():
    manifest = load_packaged_manifest('robot_state', 'robot_state.schema.json')
    perms = packaged_rule_permissions('robot_state', 'robot_state.schema.json')
    rules = load_all_rules().rules
    marked = {name for name, rule in rules.items()
              if any(step.get('action') == 'MARK_UNKNOWN'
                     for step in rule.get('on_missing', []))}
    assert perms.allowed_paths == frozenset(rules)
    assert perms.unknown_status_paths == frozenset(marked)
    assert ROBOT_STATE.allowed_paths == perms.allowed_paths
    assert ROBOT_STATE.unknown_status_paths == perms.unknown_status_paths
    assert ResolutionConsistencyChecker().check().valid


def test_manifest_is_schema_validated():
    schema = SchemaRegistry()
    doc = yaml.safe_load(MANIFEST.read_text())
    assert not schema.validate_errors(doc, 'resolution_contract_binding.schema.json')


@pytest.mark.parametrize('mutation', [
    lambda o: o.update(version=2),
    lambda o: o.update(document_type='transport_task'),
    lambda o: o.update(schema_name='transport_task.schema.json'),
    lambda o: o.update(extra_permission='yes'),
    lambda o: o.update(allowed_paths=['robot_id']),
    lambda o: o.update(unknown_status_paths=['faults.status']),
    lambda o: o['rule_modules'].append(o['rule_modules'][0]),
    lambda o: o['rule_modules'].append('../new_module'),
    lambda o: o['reviewed_inputs'].update({'some.field': ''}),
])
def test_manifest_schema_rejects_invalid_or_unsafe_edits(mutation):
    schema = SchemaRegistry()
    sample = yaml.safe_load(MANIFEST.read_text())
    mutation(sample)
    assert schema.validate_errors(sample, 'resolution_contract_binding.schema.json') or (
        sample['document_type'] != 'robot_state'
        or sample['schema_name'] != 'robot_state.schema.json'
    )


def test_duplicate_yaml_keys_are_rejected(monkeypatch):
    import backbone_contracts.resolution.contracts.manifest as module
    raw = MANIFEST.read_text() + '\nversion: 1\n'

    class FakeFile:
        def read_text(self, **kwargs):
            return raw

    class FakeRoot:
        def joinpath(self, *args):
            return FakeFile()

    old_files = module.resources.files
    monkeypatch.setattr(module.resources, 'files',
                        lambda package: FakeRoot() if package == 'resolution'
                        else old_files(package))
    module.load_packaged_manifest.cache_clear()
    try:
        with pytest.raises(ConfigurationError, match='Duplicate YAML key'):
            module.load_packaged_manifest('robot_state', 'robot_state.schema.json')
    finally:
        module.load_packaged_manifest.cache_clear()


def test_rule_module_mismatch_is_a_hard_error():
    manifest = load_packaged_manifest('robot_state', 'robot_state.schema.json')
    with pytest.raises(ConfigurationError, match='Rule modules differ'):
        replace(ROBOT_STATE, rule_modules=manifest.rule_modules[:-1])


def test_manifest_cannot_activate_unimplemented_contracts():
    with pytest.raises((ConfigurationError, FileNotFoundError)):
        load_packaged_manifest('transport_task', 'transport_task.schema.json')
