"""Declared capabilities and evidence providers, not execution authorization."""
from __future__ import annotations

from typing import Any, Mapping

from ..types.identifiers import RobotId
from ..validation.robot_profile_validator import RobotProfileValidator
from ..validation.result import ValidationReport
from ..validation.local_checks import check_capability_local
from ..validation.result import ValidationReport
from .schema_contract import SchemaContract


class RobotCapabilities(SchemaContract):
    schema_name = 'capabilities.schema.json'

    @property
    def robot_id(self) -> RobotId:
        return RobotId(self.require_value('robot_id'))

    @property
    def profile_revision(self) -> str:
        return self.require_value('profile_revision')

    @property
    def capability_revision(self) -> str:
        return self.require_value('capability_revision')

    @property
    def capability_profiles(self) -> dict[str, Any]:
        return self.require_value('capability_profiles')

    def capability(self, name: str) -> dict[str, Any]:
        return self.capability_profiles[name]

    def check_consistency(self, profile: Mapping[str, Any]) -> ValidationReport:
        return RobotProfileValidator().check(profile, capabilities=self.to_dict())

    def check_local(self) -> ValidationReport:
        """Validate local domain invariants beyond JSON Schema structure."""
        return check_capability_local(self.to_dict())
