"""A separate contract reuses the shared resolver without robot-state internals."""
from importlib import resources
import json
from pathlib import Path
import shutil
from types import MappingProxyType

import pytest
import yaml

from backbone_contracts.errors import ConfigurationError
from backbone_contracts.resolution import ResolutionEngine
from backbone_contracts.resolution import contracts, config, trusted_sources
from backbone_contracts.resolution.consistency import assert_default_resolution_consistency
from backbone_contracts.resolution.contracts.base import ContextSession, ResolutionContract
from backbone_contracts.resolution.contracts.manifest import load_packaged_manifest, packaged_rule_permissions
from backbone_contracts.schema_registry import SchemaRegistry
from backbone_contracts.types.enums import ResolutionMode
from backbone_contracts.validation.schema_validator import SchemaValidator

ROOT = Path(__file__).resolve().parents[1]


def clear_configuration_caches():
    for function in (config.registered_policy_modules, config._configuration_schemas,
                     config._packaged_schema_index, trusted_sources._config_schema_registry,
                     load_packaged_manifest, packaged_rule_permissions,
                     assert_default_resolution_consistency):
        function.cache_clear()


@pytest.fixture
def packaged_extension(tmp_path, monkeypatch):
    """Simulate reviewed installed package resources; production stays robot-state-only."""
    for name in ('schema', 'resolution'):
        shutil.copytree(ROOT / name, tmp_path / name)
    original_files = resources.files
    def package_files(package):
        path = tmp_path.joinpath(*package.split('.'))
        return path if path.is_dir() else original_files(package)
    clear_configuration_caches()
    monkeypatch.setattr(resources, 'files', package_files)
    yield tmp_path
    clear_configuration_caches()


def write_json(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document))


def write_yaml(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(document))


def install_map_metadata(root, monkeypatch):
    # This test contract only handles a descriptive label, not a navigation map. #
    write_json(root / 'schema' / 'map_metadata.schema.json', {
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        '$id': 'map_metadata.schema.json', 'type': 'object',
        'required': ['schema_version', 'map_label'], 'additionalProperties': False,
        'properties': {'schema_version': {'const': 1}, 'map_label': {'type': 'string', 'minLength': 1}},
    })
    for kind in ('sources', 'defaults'):
        schema = {
            '$schema': 'https://json-schema.org/draft/2020-12/schema',
            '$id': f'map_metadata_{kind}.schema.json',
            'allOf': [{'$ref': f'resolution/resolution_{kind}.schema.json'}],
            'properties': {kind: {'maxProperties': 0}},
        }
        if kind == 'defaults':
            schema['properties'] = {
                'document_type': {'const': 'map_metadata'},
                'defaults': {'minProperties': 1, 'additionalProperties': {
                    'type': 'object', 'required': ['method', 'target_path', 'value'],
                    'additionalProperties': False,
                    'properties': {'method': {'const': 'CONSTANT'},
                                   'target_path': {'const': 'map_label'},
                                   'value': {'type': 'string'}},
                }},
            }
        write_json(root / 'schema' / f'map_metadata_{kind}.schema.json', schema)
    write_yaml(root / 'resolution' / 'sources' / 'map_metadata.yaml', {'version': 1, 'sources': {}})
    write_yaml(root / 'resolution' / 'contracts' / 'map_metadata' / 'defaults.yaml', {
        'version': 1, 'document_type': 'map_metadata',
        'defaults': {'MAP_LABEL': {'method': 'CONSTANT', 'target_path': 'map_label', 'value': 'Reviewed label'}},
    })
    write_yaml(root / 'resolution' / 'contracts' / 'map_metadata' / 'rules' / 'common.yaml', {
        'version': 2, 'document_type': 'map_metadata', 'schema_name': 'map_metadata.schema.json',
        'rules': {'map_label': {'on_missing': [{'method': 'CONSTANT', 'source': 'MAP_LABEL'}]}},
    })
    write_yaml(root / 'resolution' / 'contracts' / 'map_metadata' / 'manifest.yaml', {
        'version': 1, 'document_type': 'map_metadata', 'schema_name': 'map_metadata.schema.json',
        'rule_modules': ['map_metadata/common'],
        'reviewed_inputs': {'schema_version': 'Producer declares the metadata version.'},
    })

    class MapValidator:
        def __init__(self, *, schemas):
            self._schemas = schemas

        # The shared resolver must not require a .schema_validator attribute. #
        def check(self, data, *, context=None):
            report = SchemaValidator(self._schemas).check(data, 'map_metadata.schema.json')
            if data.get('map_label') == 'rejected label':
                report.add('semantic', 'ERROR', 'MAP.LABEL_REJECTED', 'Label rejected', 'map_label', True)
            return report

    class MapContract(ResolutionContract):
        def context_session(self, context, registry_root):
            session = ContextSession(context)
            if context == 'unavailable':
                session.report.add('reference', 'UNKNOWN', 'MAP.CONTEXT_UNAVAILABLE',
                                   'Map metadata context unavailable', 'map_label', True)
            return session

    manifest = load_packaged_manifest('map_metadata', 'map_metadata.schema.json')
    binding = MapContract(
        document_type='map_metadata', schema_name=manifest.schema_name,
        rule_modules=manifest.rule_modules, validator_factory=MapValidator,
        reviewed_inputs=manifest.reviewed_inputs,
        sources_schema_name='map_metadata_sources.schema.json',
        defaults_schema_name='map_metadata_defaults.schema.json',
    )
    monkeypatch.setattr(contracts, 'CONTRACTS', MappingProxyType({**contracts.CONTRACTS, 'map_metadata': binding}))
    return binding


def test_new_contract_uses_registered_schemas_providers_and_validator(packaged_extension, monkeypatch):
    install_map_metadata(packaged_extension, monkeypatch)
    resolver = ResolutionEngine('FLEXIBLE', document_type='map_metadata')
    assert not hasattr(resolver.validator, 'schema_validator')
    original = {'schema_version': 1}
    result = resolver.resolve(original)
    assert original == {'schema_version': 1}
    assert result.candidate == {'schema_version': 1, 'map_label': 'Reviewed label'}
    assert result.snapshot_outcome == 'VALID_SNAPSHOT'
    assert result.actions[0].action == 'CONSTANT'
    assert resolver.resolve({'schema_version': 1, 'map_label': 'rejected label'}).snapshot_outcome == 'REJECT_SNAPSHOT'

    failure = resolver.resolve(original, context='unavailable')
    assert failure.snapshot_outcome == 'REJECT_SNAPSHOT'
    assert [(f.code, f.path) for f in failure.report.findings] == [('MAP.CONTEXT_UNAVAILABLE', 'map_label')]


def test_registered_contract_still_rejects_unauthorized_sources(packaged_extension, monkeypatch):
    install_map_metadata(packaged_extension, monkeypatch)
    path = packaged_extension / 'resolution' / 'contracts' / 'map_metadata' / 'defaults.yaml'
    data = yaml.safe_load(path.read_text())
    data['defaults']['MAP_LABEL']['target_path'] = 'schema_version'
    write_yaml(path, data)
    with pytest.raises(ConfigurationError):
        ResolutionEngine(document_type='map_metadata')


def test_new_contract_resolves_composed_schema_with_the_selected_registry(packaged_extension, monkeypatch):
    install_map_metadata(packaged_extension, monkeypatch)
    path = packaged_extension / 'schema' / 'map_metadata.schema.json'
    schema = json.loads(path.read_text())
    properties = schema.pop('properties')
    properties['map_label'] = {'$ref': 'map_fields.schema.json#/$defs/label', 'maxLength': 32}
    schema.pop('additionalProperties')
    schema.update(allOf=[{'properties': properties}], unevaluatedProperties=False)
    write_json(path, schema)
    write_json(packaged_extension / 'schema' / 'map_fields.schema.json', {
        '$schema': 'https://json-schema.org/draft/2020-12/schema',
        '$id': 'map_fields.schema.json', '$defs': {'label': {'type': 'string', 'minLength': 3}},
    })
    schemas = SchemaRegistry(packaged_extension / 'schema')
    resolver = ResolutionEngine('FLEXIBLE', document_type='map_metadata', schemas=schemas)
    assert resolver.resolve({'schema_version': 1}).snapshot_outcome == 'VALID_SNAPSHOT'
    assert resolver.resolve({'schema_version': 1, 'map_label': 'xx'}).snapshot_outcome == 'REJECT_SNAPSHOT'


def test_policy_catalog_cannot_bypass_builtin_permission_ceiling(packaged_extension):
    catalog_path = packaged_extension / 'resolution' / 'policies' / 'catalog.yaml'
    catalog = yaml.safe_load(catalog_path.read_text())
    catalog['modes']['REVIEW_ONLY'] = 'review_only'
    write_yaml(catalog_path, catalog)
    write_yaml(packaged_extension / 'resolution' / 'policies' / 'review_only.yaml', {
        'version': 1, 'mode': 'REVIEW_ONLY', 'policy_id': 'review_only',
        'allowed_methods': [], 'allowed_actions': ['REQUEST_SOURCE'],
    })
    assert 'REVIEW_ONLY' not in {member.value for member in ResolutionMode}
    with pytest.raises(ConfigurationError, match='Unregistered resolution mode'):
        ResolutionEngine('REVIEW_ONLY', document_type='robot_state')
