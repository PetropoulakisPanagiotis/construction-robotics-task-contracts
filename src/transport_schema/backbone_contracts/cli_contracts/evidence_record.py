"""Offline CLI adapter for evidence_record (no execution or evidence attestation)."""
from __future__ import annotations

import argparse
from typing import Any

from ..models.evidence_record import EvidenceRecord
from ..validation.document_validator import RelatedDocumentValidator
from .schema_documents import SchemaDocumentCliHandler


class EvidenceRecordCliHandler(SchemaDocumentCliHandler):
    contract_type = 'evidence_record'

    def resolve_candidates(self, model: EvidenceRecord,
                           validator: RelatedDocumentValidator,
                           args: argparse.Namespace) -> dict[str, Any]:
        return {'status': 'REVIEW_REQUIRED',
                'document_type': self.contract_type,
                'reason': 'Source-owned fields and external references need reviewed input; no automatic values or evidence'}
