"""Common offline save/snapshot/restore commands for registered CLI families."""
from __future__ import annotations

import argparse

from ..storage.document_snapshots import DocumentSnapshots
from ..storage.json_store import JsonStore
from .base import CliResult, ContractCliHandler


def execute_document_command(command: str, args: argparse.Namespace,
                             handler: ContractCliHandler) -> CliResult:
    validator, context, scope = handler.validation_context(args)
    snapshots = DocumentSnapshots(args.contract_type, validator, context=context)
    store = JsonStore(validator)

    if command == 'snapshot':
        return CliResult(0, {**snapshots.snapshot(args.path),
                             'validation_scope': 'BACKUP_ONLY_NOT_ADMISSION'})
    if command == 'snapshots':
        return CliResult(0, {'path': str(args.path), 'snapshots': snapshots.list(args.path)})
    if command == 'restore':
        return CliResult(0, {**snapshots.restore(args.path, args.snapshot_id,
                                                output=args.output),
                             'validation_scope': scope})
    if command == 'save':
        if args.output.resolve() == args.path.resolve():
            raise ValueError('Save to a distinct output path; use set/patch for in-place edits')
        JsonStore._require_offline_edit_target(args.output)
        document = store.read(args.path, context=context)
        store.save(args.output, document, overwrite=args.overwrite, context=context,
                   before_write=snapshots.snapshot_locked if args.overwrite else None)
        return CliResult(0, {'path': str(args.output), 'operation': 'save',
                             'validation_scope': scope, 'runtime_admission': 'NOT_ASSESSED'})
    raise ValueError(f'Unsupported document operation: {command}')
