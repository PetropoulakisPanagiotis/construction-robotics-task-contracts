"""Revisioned environment assets; declarations never establish map registration."""
from __future__ import annotations

from typing import Any

from ..types.identifiers import EnvironmentId
from ..validation.local_checks import check_resource_local
from ..validation.result import ValidationReport
from .schema_contract import SchemaContract


class EnvironmentResource(SchemaContract):
    schema_name = 'environment_resource.schema.json'

    @property
    def environment_id(self) -> EnvironmentId:
        return EnvironmentId(self.require_value('environment_id'))

    @property
    def revision(self) -> int:
        return self.require_value('revision')

    @property
    def topology_refs(self) -> list[str]:
        return self.require_value('topology_refs')

    @property
    def assets(self) -> dict[str, Any]:
        return self.require_value('assets')

    def resource_ref(self, asset_ref: str) -> dict[str, str]:
        """Build an exact reference for an existing asset; no frame inference."""
        if asset_ref not in self.assets:
            raise KeyError(asset_ref)
        return {'environment_ref': str(self.environment_id), 'asset_ref': asset_ref}

    def check_local(self) -> ValidationReport:
        """Validate local domain invariants beyond JSON Schema structure."""
        return check_resource_local(self.to_dict())
