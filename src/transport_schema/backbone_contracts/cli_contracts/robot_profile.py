"""Offline CLI adapter for robot_profile contracts."""
from __future__ import annotations

import argparse
from typing import Any

from ..models.robot_profile import RobotProfile
from ..validation.document_validator import RelatedDocumentValidator
from .schema_documents import SchemaDocumentCliHandler


class RobotProfileCliHandler(SchemaDocumentCliHandler):
    """Keep contract-specific candidate resolution outside the shared editor."""

    contract_type = 'robot_profile'

    def resolve_candidates(self, model: RobotProfile,
                           validator: RelatedDocumentValidator,
                           args: argparse.Namespace) -> dict[str, Any]:
        return {'robot_id': model.robot_id, 'profile_revision': model.profile_revision,
                'capability_artifacts': [item for item in model.require_value('artifacts')
                                         if item['kind'] == 'capability_profile']}
