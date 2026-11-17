"""Offline CLI adapter for verification_rule contracts."""
from __future__ import annotations

import argparse
from typing import Any

from ..models.verification_rule import VerificationRule
from ..validation.document_validator import RelatedDocumentValidator
from .schema_documents import SchemaDocumentCliHandler


class VerificationRuleCliHandler(SchemaDocumentCliHandler):
    """Keep contract-specific candidate resolution outside the shared editor."""

    contract_type = 'verification_rule'

    def resolve_candidates(self, model: VerificationRule,
                           validator: RelatedDocumentValidator,
                           args: argparse.Namespace) -> dict[str, Any]:
        if validator.capabilities is None:
            raise ValueError('--capabilities is required to propose evidence providers')
        return model.candidates(validator.capabilities)
