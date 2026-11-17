"""Schema-backed offline CLI workflows; reuse models, validators and JsonStore.

Consistency checks are opt-in by supplying companion files. CLI outputs always
label the validation scope. No command activates hardware or map resources.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from abc import abstractmethod
from typing import Any

from ..errors import ContractValidationError
from ..validation.domain_settings import load_domain_validation_settings
from ..validation.document_validator import RelatedDocumentValidator
from ..storage.contract_catalog import CONTRACT_TYPES, ContractCatalog
from ..storage.json_codec import strict_json_loads
from ..storage.json_store import JsonStore
from .base import CliResult, ContractCliHandler, parse_cli_value


def _document(path: Path) -> dict[str, Any]:
    return strict_json_loads(path.read_text(encoding='utf-8'))


def _resources(folder: Path) -> dict[str, dict[str, Any]]:
    """Require unique environment identities rather than overwriting duplicates."""
    if not folder.is_dir():
        raise ValueError(f'Environment resource directory does not exist: {folder}')
    resources = {}
    for path in sorted(folder.glob('*.json')):
        document = _document(path)
        identity = document.get('environment_id')
        if not isinstance(identity, str) or identity in resources or path.stem != identity:
            raise ValueError(f'Duplicate or invalid environment resource filename: {path}')
        resources[identity] = document
    return resources


def _registrations(folder: Path) -> dict[str, dict[str, Any]]:
    """Load an explicit revision set; reject duplicates and misleading filenames."""
    if not folder.is_dir():
        raise ValueError(f'Spatial-registration directory does not exist: {folder}')
    result = {}
    for path in sorted(folder.glob('*.json')):
        document = _document(path)
        identity = document.get('registration_id')
        if not isinstance(identity, str) or identity in result or path.stem != identity:
            raise ValueError(f'Duplicate or invalid registration filename: {path}')
        result[identity] = document
    return result


class SchemaDocumentCliHandler(ContractCliHandler):
    """Shared offline commands; contract-specific resolution belongs to adapters."""

    @property
    def model_cls(self):
        return CONTRACT_TYPES[self.contract_type][0]

    def validation_context(self, args: argparse.Namespace):
        validator = self._validator(args)
        return validator, None, validator.validation_scope

    def add_domain_arguments(self, command: str, parser: argparse.ArgumentParser) -> None:
        """Each family owns any switches needed for domain-specific resolution."""

    @abstractmethod
    def resolve_candidates(self, model, validator, args: argparse.Namespace):
        """Return declared candidates; never assert physical/runtime validation."""

    def add_arguments(self, command: str, parser: argparse.ArgumentParser) -> None:
        if command in ('validate', 'resolve', 'resolve-fields', 'set', 'delete', 'register', 'patch', 'save', 'restore'):
            parser.add_argument('--profile', type=Path)
            parser.add_argument('--capabilities', type=Path)
            parser.add_argument('--zones', type=Path)
            parser.add_argument('--resources-dir', type=Path)
            parser.add_argument('--registrations-dir', type=Path)
            parser.add_argument('--validation-config', type=Path)
        if command == 'resolve-fields':
            parser.add_argument('--mode', choices=['STRICT', 'ASSISTED', 'FLEXIBLE'], default='ASSISTED')
            parser.add_argument('--policy-selection', type=Path)
            parser.add_argument('--include-optional', action='store_true',
                                help='Attempt approved completion of optional metadata')
            parser.add_argument('--registry-root', type=Path)
        if command == 'patch':
            parser.add_argument('patch_file', type=Path)
            parser.add_argument('--output', type=Path)
            parser.add_argument('--dry-run', action='store_true')
        if command == 'delete':
            parser.add_argument('field')
            parser.add_argument('--output', type=Path)
        self.add_domain_arguments(command, parser)

    def _validator(self, args: argparse.Namespace) -> RelatedDocumentValidator:
        return RelatedDocumentValidator(
            self.contract_type,
            profile=_document(args.profile) if getattr(args, 'profile', None) else None,
            capabilities=_document(args.capabilities) if getattr(args, 'capabilities', None) else None,
            zones=_document(args.zones) if getattr(args, 'zones', None) else None,
            resources=_resources(args.resources_dir) if getattr(args, 'resources_dir', None) else None,
            resource_root=args.resources_dir.parent if getattr(args, 'resources_dir', None) else None,
            registrations=_registrations(args.registrations_dir)
                if getattr(args, 'registrations_dir', None) else None,
            settings=load_domain_validation_settings(self.contract_type, getattr(args, 'validation_config', None)),
        )

    def execute(self, command: str, args: argparse.Namespace) -> CliResult:
        validator = self._validator(args) if command != 'get' else None
        if command == 'register':
            document = _document(args.path)
            report = validator.check(document)
            if not report.valid:
                raise ContractValidationError(report)
            result = ContractCatalog(args.registry_root).register(self.contract_type, document)
            return CliResult(0, {**result, 'validation_scope': validator.validation_scope,
                                 'decision': report.decision})
        if command == 'resolve-fields':
            from ..resolution.engine import ResolutionEngine
            from ..resolution.config import load_policy_selection
            selection = (load_policy_selection(args.policy_selection)
                         if args.policy_selection is not None else None)
            if selection is not None and selection.document_type != self.contract_type:
                raise ValueError('Resolution selection targets a different document family')
            context = dict(profile=validator.profile, capabilities=validator.capabilities,
                           zones=validator.zones, resources=validator.resources,
                           resource_root=validator.resource_root,
                           registrations=validator.registrations)
            resolved = ResolutionEngine(document_type=self.contract_type,
                                        policy_selection=selection,
                                        mode=None if selection is not None else args.mode).resolve(
                                            _document(args.path), context=context,
                                            registry_root=args.registry_root,
                                            include_optional=args.include_optional)
            return CliResult(0 if resolved.report.valid else 2, resolved.to_dict())
        if command == 'patch':
            from ..storage.json_codec import strict_json_value_loads
            operations = strict_json_value_loads(args.patch_file.read_text(encoding='utf-8'))
            from ..storage.document_snapshots import DocumentSnapshots
            snapshots = DocumentSnapshots(self.contract_type, validator)
            candidate = JsonStore(validator).patch(args.path, operations, model_cls=self.model_cls,
                                                    output=args.output, dry_run=args.dry_run,
                                                    before_write=snapshots.snapshot_locked)
            if args.dry_run:
                return CliResult(0, {'candidate': candidate,
                                     'validation_scope': validator.validation_scope,
                                     'runtime_admission': 'NOT_ASSESSED'})
            return CliResult(0, {'path': str(args.output or args.path), 'operation': 'patch',
                                 'validation_scope': validator.validation_scope,
                                 'runtime_admission': 'NOT_ASSESSED'})
        if command in ('validate', 'resolve'):
            document = _document(args.path)
            report = validator.check(document)
            scope = validator.validation_scope
            if command == 'validate' or not validator.schema.check(document).valid:
                return CliResult(0 if report.valid else 2,
                                 {**report.to_dict(), 'validation_scope': scope,
                                  'runtime_admission': 'NOT_ASSESSED'})
            model = self.model_cls(document)
            candidate = self.resolve_candidates(model, validator, args)
            return CliResult(0 if report.valid else 2, {**report.to_dict(), 'validation_scope': scope,
                                 'runtime_admission': 'NOT_ASSESSED', 'candidates': candidate})

        if command == 'get':
            model = self.model_cls.load(args.path)
            value = model.require_value(args.field)
            if isinstance(value, str) and not args.json:
                return CliResult(0, value)
            return CliResult(0, json.dumps(value, indent=2, allow_nan=False))

        if command in ('set', 'delete'):
            if args.output is not None and args.output.resolve() == args.path.resolve():
                raise ValueError('Omit --output for in-place editing')
            from ..storage.document_snapshots import DocumentSnapshots
            snapshots = DocumentSnapshots(self.contract_type, validator)
            store = JsonStore(validator)
            if args.output is None:
                if command == 'set':
                    value = parse_cli_value(args.value, force_json=args.json,
                                            force_string=args.string)
                    store.edit(args.path, {args.field: value}, model_cls=self.model_cls,
                               create=args.create, before_write=snapshots.snapshot_locked)
                else:
                    store.delete(args.path, args.field, model_cls=self.model_cls,
                                 before_write=snapshots.snapshot_locked)
                return CliResult(0, {'path': str(args.path), 'operation': command,
                                     'validation_scope': validator.validation_scope})
            model = self.model_cls.load(args.path, validator=validator)
            if command == 'set':
                value = parse_cli_value(args.value, force_json=args.json,
                                        force_string=args.string)
                model.update({args.field: value}, create=args.create)
            else:
                model.delete_value(args.field)
            model.save(args.output)
            return CliResult(0, {'path': str(args.output), 'operation': command,
                                 'validation_scope': validator.validation_scope})

        raise ValueError(f'Unsupported operation {command} on {self.contract_type}')
