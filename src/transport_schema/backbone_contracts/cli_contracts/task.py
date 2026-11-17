"""Offline CLI adapter for task (no execution or evidence attestation)."""
from __future__ import annotations

import argparse
from typing import Any

from pathlib import Path
from ..storage.json_codec import strict_json_loads
from ..models.task import Task
from ..validation.document_validator import RelatedDocumentValidator
from .schema_documents import SchemaDocumentCliHandler


def load_child_tasks(directory: Path | None) -> list[dict] | None:
    """Read exact child task documents; never select a newer revision implicitly."""
    if directory is None:
        return None
    if not directory.is_dir():
        raise ValueError('Child-task directory unavailable')
    from ..validation.schema_validator import SchemaValidator
    children = []
    keys = set()
    for path in sorted(directory.rglob('*.json')):
        document = strict_json_loads(path.read_text(encoding='utf-8'))
        report = SchemaValidator().check(document, 'task.schema.json')
        if not report.valid:
            raise ValueError(f'Invalid task in children directory {path}: {report}')
        key = (document['task_id'], document['task_revision'])
        if key in keys:
            raise ValueError(f'Duplicate task revision in children directory: {key!r}')
        keys.add(key)
        children.append(document)
    return children


class TaskCliHandler(SchemaDocumentCliHandler):
    contract_type = 'task'

    def add_domain_arguments(self, command: str, parser: argparse.ArgumentParser) -> None:
        if command in ('validate', 'resolve', 'resolve-fields', 'register', 'set', 'patch', 'save', 'delete', 'restore'):
            parser.add_argument('--children-dir', type=Path)

    def _validator(self, args: argparse.Namespace) -> RelatedDocumentValidator:
        validator = super()._validator(args)
        validator.children = load_child_tasks(getattr(args, 'children_dir', None))
        return validator

    def resolve_candidates(self, model: Task,
                           validator: RelatedDocumentValidator,
                           args: argparse.Namespace) -> dict[str, Any]:
        return {'status': 'REVIEW_REQUIRED',
                'document_type': self.contract_type,
                'reason': 'Source-owned fields and external references need reviewed input; no automatic values or evidence'}
