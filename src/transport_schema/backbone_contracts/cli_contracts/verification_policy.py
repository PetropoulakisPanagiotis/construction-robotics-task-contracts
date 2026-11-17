"""Offline CLI adapter for verification_policy (no execution or evidence attestation)."""
from __future__ import annotations

import argparse
from typing import Any

from ..models.verification_policy import VerificationPolicy
from ..validation.document_validator import RelatedDocumentValidator
from .schema_documents import SchemaDocumentCliHandler


class VerificationPolicyCliHandler(SchemaDocumentCliHandler):
    contract_type = 'verification_policy'

    def resolve_candidates(self, model: VerificationPolicy,
                           validator: RelatedDocumentValidator,
                           args: argparse.Namespace) -> dict[str, Any]:
        return {'status': 'REVIEW_REQUIRED',
                'document_type': self.contract_type,
                'reason': 'Source-owned fields and external references need reviewed input; no automatic values or evidence'}
