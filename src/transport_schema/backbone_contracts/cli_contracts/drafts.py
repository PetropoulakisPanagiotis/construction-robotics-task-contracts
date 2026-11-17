"""Explicit syntax-only JSON workflows for unsupported document families."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from ..models.json_draft import DraftValidator, JsonDraft
from ..storage.json_codec import strict_json_loads, strict_json_value_loads
from ..storage.json_store import JsonStore
from .base import parse_cli_value


def add_draft_parsers(parser: argparse.ArgumentParser) -> None:
    p = parser.add_subparsers(dest='draft_command', required=True)
    for action in ('validate', 'get', 'set', 'delete', 'patch'):
        op = p.add_parser(action, help='Syntax-only JSON draft ' + action)
        op.add_argument('path', type=Path)
        if action in ('get', 'set', 'delete'):
            op.add_argument('field')
        if action == 'set':
            op.add_argument('value')
            form = op.add_mutually_exclusive_group()
            form.add_argument('--string', action='store_true')
            form.add_argument('--json', action='store_true')
            op.add_argument('--create', action='store_true')
        if action == 'patch':
            op.add_argument('patch_file', type=Path)
            op.add_argument('--dry-run', action='store_true')
        if action in ('set', 'delete', 'patch'):
            op.add_argument('--output', type=Path)


def run_draft(args: argparse.Namespace) -> tuple[int, object]:
    action = args.draft_command
    validator = DraftValidator()
    store = JsonStore(validator)
    if action == 'validate':
        document = strict_json_loads(args.path.read_text(encoding='utf-8'))
        report = validator.check(document)
        return 0 if report.valid else 2, {**report.to_dict(),
            'validation_scope': 'SYNTAX_ONLY_NO_DOMAIN_SCHEMA', 'runtime_admission': 'NOT_ASSESSED'}
    if action == 'get':
        return 0, JsonDraft.load(args.path).require_value(args.field)
    if action == 'patch':
        operations = strict_json_value_loads(args.patch_file.read_text(encoding='utf-8'))
        candidate = store.patch(args.path, operations, model_cls=JsonDraft,
                                output=args.output, dry_run=args.dry_run)
        if args.dry_run:
            return 0, {'candidate': candidate, 'validation_scope': 'SYNTAX_ONLY_NO_DOMAIN_SCHEMA'}
    elif action == 'set':
        value = parse_cli_value(args.value, force_json=args.json, force_string=args.string)
        if args.output:
            from ..base import set_path
            document = store.read(args.path)
            set_path(document, args.field, value, create=args.create)
            store.save(args.output, document)
        else:
            store.edit(args.path, {args.field: value}, model_cls=JsonDraft, create=args.create)
    elif action == 'delete':
        if args.output:
            from ..base import delete_path
            document = store.read(args.path)
            delete_path(document, args.field)
            store.save(args.output, document)
        else:
            store.delete(args.path, args.field, model_cls=JsonDraft)
    return 0, {'path': str(args.output or args.path), 'operation': action,
               'validation_scope': 'SYNTAX_ONLY_NO_DOMAIN_SCHEMA',
               'contract_validated': False, 'runtime_admission': 'NOT_ASSESSED'}
