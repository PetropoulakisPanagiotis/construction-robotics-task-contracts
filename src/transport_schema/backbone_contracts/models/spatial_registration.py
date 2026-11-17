"""Revisioned source-to-target spatial registration declaration."""
from __future__ import annotations

from ..validation.spatial_registration_validator import SpatialRegistrationValidator
from ..validation.result import ValidationReport
from .schema_contract import SchemaContract


class SpatialRegistration(SchemaContract):
    schema_name = 'spatial_registration.schema.json'

    @property
    def registration_id(self) -> str:
        return self.require_value('registration_id')

    @property
    def revision(self) -> int:
        return self.require_value('revision')

    def check_local(self) -> ValidationReport:
        return SpatialRegistrationValidator().check(self.to_dict(), local_only=True)
