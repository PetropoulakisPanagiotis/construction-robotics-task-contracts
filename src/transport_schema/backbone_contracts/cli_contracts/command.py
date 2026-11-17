"""Offline CLI adapter for command (no execution or evidence attestation)."""
from __future__ import annotations

import argparse
from typing import Any

from ..models.command import TaskCommand
from ..validation.document_validator import RelatedDocumentValidator
from .schema_documents import SchemaDocumentCliHandler


class CommandCliHandler(SchemaDocumentCliHandler):
    contract_type = 'command'

    def resolve_candidates(self, model: TaskCommand,
                           validator: RelatedDocumentValidator,
                           args: argparse.Namespace) -> dict[str, Any]:
        return {'status': 'REVIEW_REQUIRED',
                'document_type': self.contract_type,
                'reason': 'Source-owned fields and external references need reviewed input; no automatic values or evidence'}
