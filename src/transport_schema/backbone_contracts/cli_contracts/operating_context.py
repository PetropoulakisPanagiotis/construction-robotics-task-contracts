"""Offline CLI adapter for operating_context contracts."""
from __future__ import annotations

import argparse
from typing import Any

from ..models.operating_context import RobotOperatingContext
from ..validation.document_validator import RelatedDocumentValidator
from .schema_documents import SchemaDocumentCliHandler


class OperatingContextCliHandler(SchemaDocumentCliHandler):
    """Keep contract-specific candidate resolution outside the shared editor."""

    contract_type = 'operating_context'

    def resolve_candidates(self, model: RobotOperatingContext,
                           validator: RelatedDocumentValidator,
                           args: argparse.Namespace) -> dict[str, Any]:
        return {'robot_id': model.robot_id, 'profile_revision': model.profile_revision,
                'context_revision': model.revision,
                'authorized_zone_refs': model.authorized_zone_refs}
