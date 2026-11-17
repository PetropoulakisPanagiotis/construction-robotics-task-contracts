"""Offline CLI adapter for parent-to-child execution binding manifests."""
from __future__ import annotations

import argparse
from typing import Any

from ..models.composite_execution import CompositeExecution
from ..validation.document_validator import RelatedDocumentValidator
from .schema_documents import SchemaDocumentCliHandler


class CompositeExecutionCliHandler(SchemaDocumentCliHandler):
    contract_type = 'composite_execution'

    def resolve_candidates(self, model: CompositeExecution,
                           validator: RelatedDocumentValidator,
                           args: argparse.Namespace) -> dict[str, Any]:
        return {'status': 'REVIEW_REQUIRED', 'document_type': self.contract_type,
                'reason': 'Execution identities and attempt bindings require an authoritative coordinator'}
