"""
Load the packaged contract manifest and derive permissions from trusted rules.

The manifest selects reviewed package-owned rule modules and documents producer
responsibilities. Only rules bundled in those modules can authorize a target or
MARK_UNKNOWN; caller-supplied rule files cannot grant themselves permission.
Validators, provider methods, and contract activation remain explicit in Python.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from types import MappingProxyType
from typing import Mapping
import yaml

from ...types.enums import ResolutionAction

from ...errors import ConfigurationError
from ...schema_registry import SchemaRegistry
from ...yaml_loader import NoDuplicateSafeLoader

# YAML repr #
@dataclass(frozen=True)
class ResolutionManifest:
    document_type: str
    schema_name: str
    rule_modules: tuple[str, ...]
    reviewed_inputs: Mapping[str, str]

# With cache #
@lru_cache(maxsize=None)
def load_packaged_manifest(document_type: str, schema_name: str) -> ResolutionManifest:
    """
    Return a schema-validated, immutable packaged contract declaration.

    Only packaged resolution/contracts/<type>/manifest.yaml files are considered; arbitrary
    paths are not accepted. Contract activation remains Python-registered.
    """
    if not isinstance(document_type, str) or not re.fullmatch(r'[a-z][a-z0-9_]*', document_type):
        raise ConfigurationError('Invalid resolution contract identifier')
    try:
        raw = resources.files('resolution').joinpath(
            'contracts', document_type, 'manifest.yaml'
        ).read_text(encoding='utf-8')
        obj = yaml.load(raw, Loader=NoDuplicateSafeLoader)

    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise ConfigurationError(f'Packaged resolution manifest unavailable/invalid: {document_type}: {exc}') from exc

    if not isinstance(obj, dict):
        raise ConfigurationError('Resolution manifest root must be a mapping')

    schemas = SchemaRegistry()

    # Validate manifest #
    errors = schemas.validate_errors(obj, 'resolution_contract_binding.schema.json')
    if errors:
        first = errors[0]
        where = '.'.join(map(str, first.absolute_path)) or '<root>'
        raise ConfigurationError(f'Resolution manifest schema violation at {where}: {first.message}')

    if obj['document_type'] != document_type or obj['schema_name'] != schema_name:
        raise ConfigurationError(f'Resolution manifest identity/schema mismatch: {document_type}')

    if schema_name not in schemas.schemas:
        raise ConfigurationError(f'Resolution contract schema unavailable: {schema_name}')

    return ResolutionManifest(
        document_type=obj['document_type'],
        schema_name=obj['schema_name'],
        rule_modules=tuple(obj['rule_modules']),
        reviewed_inputs=MappingProxyType(dict(obj['reviewed_inputs'])),
    )


@dataclass(frozen=True)
class PackagedRulePermissions:
    """
    Derived target permissions from shipped and reviewed rule modules only.
    """

    allowed_paths: frozenset[str]
    unknown_status_paths: frozenset[str]


@lru_cache(maxsize=None)
def packaged_rule_permissions(document_type: str, schema_name: str) -> PackagedRulePermissions:
    """
    Derive authorizations from bundled YAML, never from caller-supplied rules.

    Rule modules must be selected by a registered manifest. This function reads
    only package resources, so an externally supplied file cannot add a target
    or permit MARK_UNKNOWN simply by declaring itself a rule.
    """
    manifest = load_packaged_manifest(document_type, schema_name)

    schemas = SchemaRegistry()
    allowed: set[str] = set()
    unknown: set[str] = set()
    for module in manifest.rule_modules:
        # Each module must belong to this exact contract; never cross-read rules. #
        family, _, rule_name = module.partition('/')
        if family != document_type or not re.fullmatch(r'[a-z][a-z0-9_]*', rule_name):
            raise ConfigurationError(f'Rule module belongs to another contract: {module}')
        try:
            raw = resources.files('resolution').joinpath(
                'contracts', document_type, 'rules', rule_name + '.yaml'
            ).read_text(encoding='utf-8')
            obj = yaml.load(raw, Loader=NoDuplicateSafeLoader)
        except (OSError, UnicodeError, yaml.YAMLError) as exc:
            raise ConfigurationError(f'Invalid packaged resolution rules: {module}: {exc}') from exc

        if not isinstance(obj, dict):
            raise ConfigurationError(f'Packaged rule module must be a mapping: {module}')

        errors = schemas.validate_errors(obj, 'resolution_rules.schema.json')
        if errors:
            raise ConfigurationError(f'Invalid packaged rule module {module}: {errors[0].message}')

        if obj.get('document_type') != document_type or obj.get('schema_name') != schema_name or obj.get('version') != 2:
            raise ConfigurationError(f'Packaged rule module targets a different contract: {module}')

        # Collect allowed/unknown paths #
        for path, rule in obj['rules'].items():
            if path in allowed:
                raise ConfigurationError(f'Duplicate packaged rule target across modules: {path}')

            allowed.add(path)

            if any(step.get('action') == ResolutionAction.MARK_UNKNOWN.value
                   for step in rule.get('on_missing', [])):
                unknown.add(path)

    return PackagedRulePermissions(frozenset(allowed), frozenset(unknown))
