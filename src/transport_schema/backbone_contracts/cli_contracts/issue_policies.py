"""Offline CLI adapter for issue_policies (no execution or evidence attestation)."""
from __future__ import annotations

import argparse
from typing import Any

from ..models.issue_policies import IssuePolicies
from ..validation.document_validator import RelatedDocumentValidator
from .schema_documents import SchemaDocumentCliHandler


class IssuePoliciesCliHandler(SchemaDocumentCliHandler):
    contract_type = 'issue_policies'

    def resolve_candidates(self, model: IssuePolicies,
                           validator: RelatedDocumentValidator,
                           args: argparse.Namespace) -> dict[str, Any]:
        return {'status': 'REVIEW_REQUIRED',
                'document_type': self.contract_type,
                'reason': 'Source-owned fields and external references need reviewed input; no automatic values or evidence'}
