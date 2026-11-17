"""Offline CLI adapter for capabilities contracts."""
from __future__ import annotations

import argparse
from typing import Any

from ..models.capabilities import RobotCapabilities
from ..validation.document_validator import RelatedDocumentValidator
from .schema_documents import SchemaDocumentCliHandler


class CapabilitiesCliHandler(SchemaDocumentCliHandler):
    """Keep contract-specific candidate resolution outside the shared editor."""

    contract_type = 'capabilities'

    def resolve_candidates(self, model: RobotCapabilities,
                           validator: RelatedDocumentValidator,
                           args: argparse.Namespace) -> dict[str, Any]:
        return {'robot_id': model.robot_id, 'profile_revision': model.profile_revision,
                'capability_revision': model.capability_revision,
                'capability_names': sorted(model.capability_profiles)}
