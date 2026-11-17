"""
Validated YAML source definitions + fixed, field-restricted Python providers.

Only reviewed source *instances*, not executable code, can be configured. Registry
lookups and defaults remain separate. Nothing here supplies measured robot state.

UUID4 identity creation remains exclusively in creation.IdentityService.
"""
from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
import json
import yaml
from importlib import resources
from pathlib import Path
import re
from typing import Any, Mapping
from types import MappingProxyType

from ..errors import ConfigurationError
from ..schema_registry import SchemaRegistry
from .contracts import get_contract
from . import contracts as _contracts
from ..yaml_loader import NoDuplicateSafeLoader

# Shared provider types have a single canonical module #
from . import source_types as _source_types


# Register fixed Python handlers; providers depend only on source_types. #
from . import providers
METHODS = frozenset(providers.HANDLERS)

@lru_cache(maxsize=1)
def _config_schema_registry() -> SchemaRegistry:
    return SchemaRegistry()


def _read_configuration(path: str | Path | None, *, resource: str, schema_name: str,
                        schemas: SchemaRegistry | None = None) -> dict[str, Any]:
    """
        Config loader yaml
        e.g resource: "sources/robot_state.yaml"
        -> resolution/sources/robot_state.yaml
    """
    try:
        if path is None:
            raw = resources.files('resolution').joinpath(resource).read_text(encoding='utf-8')
        else:
            raw = Path(path).read_text(encoding='utf-8')

        obj = yaml.load(raw, Loader=NoDuplicateSafeLoader)

    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise ConfigurationError(f'Invalid resolution configuration {resource}: {exc}') from exc

    if not isinstance(obj, dict):
        raise ConfigurationError(f'{resource} must contain a YAML mapping')

    errors = (schemas or _config_schema_registry()).validate_errors(obj, schema_name)
    if errors:
        details = '; '.join(f'{".".join(map(str, e.absolute_path))}: {e.message}' for e in errors[:5])
        raise ConfigurationError(f'{resource} does not satisfy {schema_name}: {details}')

    return obj


def load_defaults_for_contract(document_type: str, path: str | Path | None = None, *,
                               schemas: SchemaRegistry | None = None) -> dict[str, Any]:
    """
    Read a contract-specific defaults YAML and check its declared identity.

    Reserved catalogs are deliberately empty and cannot be used to
    resolve other contracts until their schemas, authorizations and validators
    are implemented. No fallback to a shared defaults file is performed.
    """
    # Only safe identifiers naming packaged defaults YAML files are recognized #
    if not isinstance(document_type, str) or not re.fullmatch(r'[a-z][a-z0-9_]*', document_type):
        raise ConfigurationError(f'Unsupported defaults document type: {document_type}')

    available = {
        entry.name
        for entry in resources.files('resolution').joinpath('contracts').iterdir()
        if entry.is_dir() and entry.joinpath('defaults.yaml').is_file()
    }
    if document_type not in available:
        raise ConfigurationError(f'Unsupported defaults document type: {document_type}')

    resource = f'contracts/{document_type}/defaults.yaml'
    doc = _read_configuration(path, resource=resource,
                              schema_name='resolution_defaults.schema.json', schemas=schemas)
    if doc['document_type'] != document_type:
        raise ConfigurationError(
            f'Defaults document type mismatch: expected {document_type}, '
            f'got {doc["document_type"]}'
        )

    # Reserved catalogs may be inspected, but only registered contracts can use values. #
    contract = _contracts.CONTRACTS.get(document_type)
    if contract is None:
        if doc['defaults']:
            raise ConfigurationError(f'Unimplemented contract cannot supply defaults: {document_type}')
    else:
        errors = (schemas or _config_schema_registry()).validate_errors(doc, contract.defaults_schema_name)
        if errors:
            raise ConfigurationError(f'{resource} does not satisfy {contract.defaults_schema_name}: {errors[0].message}')
        # Non-state families have REQUEST_SOURCE-only reviewed rules. Explicit
        # Python provider approval is required before any config may fill data.
        if not contract.permits_sources and doc['defaults']:
            raise ConfigurationError(f'No value-generating defaults registered for {document_type}')

    return doc


class TrustedSources:
    """
    Configurable instances of approved, non-arbitrary Python source providers.

    A custom catalog is supplied explicitly and validated on construction. A
    resolver constructed with it must use the matching catalog for rule checks.
    """

    def __init__(self, *, sources_path: str | Path | None = None,
                 defaults_path: str | Path | None = None,
                 document_type: str = 'robot_state',
                 schemas: SchemaRegistry | None = None):

        # schema_name, avail modules #
        # Else throws an error       #
        contract = get_contract(document_type)  # Only explicitly implemented document families.
        self.document_type = document_type
        self.schemas = schemas or _config_schema_registry()

        source_resource = f'sources/{document_type}.yaml'

        # Read resources to do mapping to vals #
        source_doc = _read_configuration(sources_path, resource=source_resource,
                                         schema_name=contract.sources_schema_name, schemas=self.schemas)

        # Predefined vals #
        default_doc = load_defaults_for_contract(document_type, defaults_path, schemas=self.schemas)
        if not contract.permits_sources and source_doc['sources']:
            raise ConfigurationError(f'No value-producing sources registered for {document_type}')

        # Read: name + key (or config) #
        # Make them read-only          #
        self.sources: Mapping[str, Mapping[str, Any]] = MappingProxyType({
            name: MappingProxyType(dict(config)) for name, config in source_doc['sources'].items()
        })
        self.defaults: Mapping[str, Mapping[str, Any]] = MappingProxyType({
            name: MappingProxyType(dict(config)) for name, config in default_doc['defaults'].items()
        })

        overlap = set(self.sources) & set(self.defaults)
        if overlap:
            raise ConfigurationError(f'Source/default IDs must be distinct: {sorted(overlap)}')

        # Merge #
        self.definitions: Mapping[str, Mapping[str, Any]] = MappingProxyType(
            {**self.sources, **self.defaults})

        # Every configured method must have one reviewed implementation. #
        for definition in self.definitions.values():
            provider = providers.get_provider(definition['method'])
            if provider.validate_definition is not None:
                provider.validate_definition(definition)

        # Config -> json -> bytes -> sha #
        self.config_digests: Mapping[str, str] = MappingProxyType({
            sid: sha256(json.dumps(dict(config), sort_keys=True, separators=(',', ':')).encode('utf-8')).hexdigest()
            for sid, config in self.definitions.items()
        })

    @property
    def bindings(self) -> dict[str, tuple[str, str]]:
        """
        Read-only projection by copy: source ID -> (method, authorized field).
        """
        # Key: Method + path, discard provider #
        return {sid: (obj['method'], obj['target_path']) for sid, obj in self.definitions.items()}

    # Registered definition - ok #
    def supports(self, source_id: str, method: str, target_path: str) -> bool:
        entry = self.definitions.get(source_id)

        return entry is not None and (entry['method'], entry['target_path']) == (method, target_path)

    # Lookup #
    def resolve(self, *, source_id: str, method: str, target_path: str,
                doc: Mapping[str, Any], registry_root: Path | str | None = None) -> _source_types.SourceValue:

        if not self.supports(source_id, method, target_path):
            raise ConfigurationError(f'Unregistered or unauthorized source: {source_id} / {method} / {target_path}')

        definition = self.definitions[source_id]
        audit_suffix = f':config_sha256={self.config_digests[source_id]}'

        # Returns a func #
        handler = providers.get_provider(method).handler
        if not callable(handler):
            raise ConfigurationError(f'Unimplemented registered method: {method}')

        # Execute handler #
        return handler(definition=definition, source_id=source_id,
                       doc=doc, registry_root=registry_root, audit_suffix=audit_suffix)
