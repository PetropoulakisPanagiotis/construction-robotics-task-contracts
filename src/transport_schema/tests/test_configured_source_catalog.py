"""Configuration boundaries: instances configurable, providers and permissions fixed."""
from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest
import yaml

from backbone_contracts.cli import main
from backbone_contracts.errors import ConfigurationError
from backbone_contracts.resolution import ResolutionEngine
from backbone_contracts.resolution.config import load_all_rules
from backbone_contracts.resolution.consistency import ResolutionConsistencyChecker
from backbone_contracts.resolution.trusted_sources import TrustedSources
from backbone_contracts.resolution.source_types import SourceUnavailable

ROOT = Path(__file__).resolve().parents[1]


def _catalogs():
    folder = ROOT / 'resolution'
    return (yaml.safe_load((folder / 'sources' / 'robot_state.yaml').read_text()),
            yaml.safe_load((folder / 'contracts' / 'robot_state' / 'defaults.yaml').read_text()))


def _make_sources(tmp_path, *, mutate_sources=None, mutate_defaults=None):
    sources, defaults = _catalogs()
    if mutate_sources:
        mutate_sources(sources)
    if mutate_defaults:
        mutate_defaults(defaults)
    sp, dp = tmp_path / 'sources.yaml', tmp_path / 'defaults.yaml'
    sp.write_text(yaml.safe_dump(sources))
    dp.write_text(yaml.safe_dump(defaults))
    return TrustedSources(sources_path=sp, defaults_path=dp), sp, dp


def test_packaged_catalogs_are_schema_valid_and_rule_consistent():
    sources = TrustedSources()
    assert set(sources.sources) == {'ACTIVE_PROFILE_REVISION', 'FILE_STATUS_MESSAGE'}
    assert set(sources.defaults) == {'ROBOT_STATUS_NOTE', 'DEFAULT_STATUS_MESSAGE', 'UNKNOWN_FAULT_STATUS'}
    assert ResolutionConsistencyChecker(sources=sources).check().valid
    assert load_all_rules(trusted_sources=sources).rules['status_message']['on_missing']


def test_configured_file_path_and_defaults_actually_change_results(tmp_path):
    sources, _sp, _dp = _make_sources(
        tmp_path,
        mutate_sources=lambda d: d['sources']['FILE_STATUS_MESSAGE'].update(path='resolution_notes/other_note.json'),
        mutate_defaults=lambda d: d['defaults']['DEFAULT_STATUS_MESSAGE'].update(value='No extra offline note'),
    )
    note = tmp_path / 'registry' / 'resolution_notes' / 'other_note.json'
    note.parent.mkdir(parents=True)
    note.write_text(json.dumps({'status_message': 'Configured non-physical note'}))
    # Registry binding must still verify the exact profile revision.
    from backbone_contracts.storage.profile_repository import ProfileRepository
    from backbone_contracts.validation.robot_state_validator import RobotStateProfileContext
    pctx = RobotStateProfileContext.load(ROOT / 'examples/robot_states/profile_contexts/husky_fixed.profile_context.json')
    repo = ProfileRepository(tmp_path)
    repo.register_revision(pctx)
    repo.activate('husky_01', 'config_02')
    doc = json.loads((ROOT / 'examples' / 'robot_states' / 'robot_state.husky_fixed.json').read_text())
    doc.pop('status_message')
    result = ResolutionEngine('ASSISTED', trusted_sources=sources, document_type='robot_state').resolve(doc, registry_root=tmp_path, include_optional=True)
    assert result.candidate['status_message'] == 'Configured non-physical note'
    assert result.snapshot_outcome == 'VALID_SNAPSHOT'
    assert any('other_note.json:sha256=' in a.source for a in result.actions)
    fallback = sources.resolve(source_id='DEFAULT_STATUS_MESSAGE', method='CONSTANT',
                               target_path='status_message', doc={})
    assert fallback.value == 'No extra offline note'
    assert ResolutionEngine('STRICT', trusted_sources=sources, document_type='robot_state').resolve(doc, registry_root=tmp_path).candidate.get('status_message') is None


def test_configured_template_is_bounded_and_requires_known_robot_id(tmp_path):
    sources, _, _ = _make_sources(tmp_path, mutate_defaults=lambda d: d['defaults']['ROBOT_STATUS_NOTE'].update(
        template='Offline note about {robot_id}'))
    assert sources.resolve(source_id='ROBOT_STATUS_NOTE', method='TEMPLATE',
                           target_path='status_message', doc={'robot_id': 'husky_01'}).value == 'Offline note about husky_01'
    with pytest.raises(SourceUnavailable):
        sources.resolve(source_id='ROBOT_STATUS_NOTE', method='TEMPLATE',
                        target_path='status_message', doc={})


@pytest.mark.parametrize('unsafe_path', [
    '../profile.json', '/etc/passwd', 'resolution_notes/../../secret.json',
    'robots/husky_01/profile.json', 'resolution_notes/snapshot.yaml',
    'resolution_notes/${ROBOT_ID}.json', 'resolution_notes/a/b.json',
])
def test_file_lookup_rejects_unsafe_or_non_note_paths(tmp_path, unsafe_path):
    with pytest.raises(ConfigurationError):
        _make_sources(tmp_path, mutate_sources=lambda d: d['sources']['FILE_STATUS_MESSAGE'].update(path=unsafe_path))


def test_file_lookup_rejects_symlinked_file_and_parent(tmp_path):
    sources = TrustedSources()
    file = tmp_path / 'registry' / 'resolution_notes' / 'status_message.json'
    file.parent.mkdir(parents=True)
    other = tmp_path / 'other.json'
    other.write_text('{"status_message":"untrusted"}')
    file.symlink_to(other)
    with pytest.raises(SourceUnavailable):
        sources.resolve(source_id='FILE_STATUS_MESSAGE', method='FILE_LOOKUP',
                        target_path='status_message', doc={}, registry_root=tmp_path)


def test_catalog_rejects_attempts_to_default_physical_state(tmp_path):
    with pytest.raises(ConfigurationError):
        _make_sources(tmp_path, mutate_defaults=lambda d: d['defaults']['DEFAULT_STATUS_MESSAGE'].update(
            target_path='subsystems.mobile_base.velocity', value='0'))
    with pytest.raises(ConfigurationError):
        _make_sources(tmp_path, mutate_defaults=lambda d: d['defaults']['UNKNOWN_FAULT_STATUS'].update(
            value='KNOWN'))
    with pytest.raises(ConfigurationError):
        _make_sources(tmp_path, mutate_sources=lambda d: d['sources']['FILE_STATUS_MESSAGE'].update(
            target_path='profile_revision'))
    with pytest.raises(ConfigurationError):
        _make_sources(tmp_path, mutate_sources=lambda d: d['sources']['ACTIVE_PROFILE_REVISION'].update(
            provider='UNTRUSTED_NETWORK_API'))


@pytest.mark.parametrize('template', [
    'Note {robot_id.__class__}', 'Note {robot_id[0]}', 'Note {robot_id!r}',
    'Note {robot_id:>3}', 'Note {timestamp}', 'Note without placeholder', 'Note {robot_id',
])
def test_template_is_not_an_expression_language(tmp_path, template):
    with pytest.raises(ConfigurationError):
        _make_sources(tmp_path, mutate_defaults=lambda d: d['defaults']['ROBOT_STATUS_NOTE'].update(template=template))


def test_duplicate_yaml_keys_and_duplicate_ids_across_catalogs_rejected(tmp_path):
    src, sp, dp = _make_sources(tmp_path)
    sp.write_text('version: 1\nversion: 1\nsources: {}\n')
    with pytest.raises(ConfigurationError):
        TrustedSources(sources_path=sp, defaults_path=dp)
    sp.write_text(yaml.safe_dump(_catalogs()[0]))
    defaults = _catalogs()[1]
    defaults['defaults']['ACTIVE_PROFILE_REVISION'] = deepcopy(defaults['defaults']['UNKNOWN_FAULT_STATUS'])
    dp.write_text(yaml.safe_dump(defaults))
    with pytest.raises(ConfigurationError):
        TrustedSources(sources_path=sp, defaults_path=dp)


def test_schema_mutation_rejects_configured_constant(tmp_path):
    from backbone_contracts.schema_registry import SchemaRegistry
    schemas = SchemaRegistry()
    schemas.schemas['robot_state.schema.json']['properties']['status_message'] = {'const': 'ONLY_THIS'}
    src, _, _ = _make_sources(tmp_path)
    report = ResolutionConsistencyChecker(schemas=schemas, sources=src).check()
    assert {'SOURCE.CONSTANT_VALUE', 'SOURCE.TEMPLATE_VALUE'} & {i.code for i in report.errors}


def test_dynamic_source_id_needs_matching_rule(tmp_path):
    sources, sp, dp = _make_sources(tmp_path, mutate_sources=lambda d: d['sources'].update(
        {'OTHER_STATUS_NOTE': {
            'method': 'FILE_LOOKUP', 'target_path': 'status_message',
            'provider': 'JSON_FIELD', 'path': 'resolution_notes/other.json', 'field': 'status_message'}}))
    assert sources.supports('OTHER_STATUS_NOTE', 'FILE_LOOKUP', 'status_message')
    assert not sources.supports('OTHER_STATUS_NOTE', 'FILE_LOOKUP', 'robot_id')
    # Rule changes are still explicit and audited, not selected by the new catalog entry.
    assert not any(step.get('source') == 'OTHER_STATUS_NOTE' for step in load_all_rules(
        trusted_sources=sources).rules['status_message']['on_missing'])


def test_cli_custom_catalog_flags(tmp_path, capsys):
    sources, sp, dp = _make_sources(
        tmp_path, mutate_defaults=lambda d: d['defaults']['ROBOT_STATUS_NOTE'].update(
            template='Custom note for {robot_id}'))
    doc = json.loads((ROOT / 'examples' / 'robot_states' / 'robot_state.husky_fixed.json').read_text())
    doc.pop('status_message')
    candidate = tmp_path / 'candidate.json'
    candidate.write_text(json.dumps(doc))
    assert main(['resolve', 'robot_state', str(candidate), '--mode', 'FLEXIBLE',
                 '--sources-config', str(sp), '--defaults-config', str(dp),
                 '--include-optional']) == 0
    result = json.loads(capsys.readouterr().out)
    assert result['candidate']['status_message'] == 'Custom note for husky_01'


def test_provenance_binds_config_and_catalog_cannot_change_in_place(tmp_path):
    original = TrustedSources()
    with pytest.raises(TypeError):
        original.defaults['DEFAULT_STATUS_MESSAGE']['value'] = 'Modified without validation'
    with pytest.raises(TypeError):
        original.definitions['INJECTED'] = {'method': 'CONSTANT'}
    modified, _, _ = _make_sources(tmp_path, mutate_defaults=lambda d: d['defaults']['DEFAULT_STATUS_MESSAGE'].update(
        value='Other descriptive default'))
    v1 = original.resolve(source_id='DEFAULT_STATUS_MESSAGE', method='CONSTANT',
                          target_path='status_message', doc={})
    v2 = modified.resolve(source_id='DEFAULT_STATUS_MESSAGE', method='CONSTANT',
                          target_path='status_message', doc={})
    assert 'config_sha256=' in v1.provenance
    assert v1.provenance != v2.provenance
