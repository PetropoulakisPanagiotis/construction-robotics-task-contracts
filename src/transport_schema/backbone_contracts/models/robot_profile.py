"""Revisioned robot inventory declarations; not proof of installed hardware."""
from __future__ import annotations

from typing import Any, Mapping

from ..types.identifiers import RobotId
from ..validation.robot_profile_validator import RobotProfileValidator
from ..validation.result import ValidationReport
from .schema_contract import SchemaContract


class RobotProfile(SchemaContract):
    schema_name = 'robot_profile.schema.json'

    @property
    def robot_id(self) -> RobotId:
        return RobotId(self.require_value('robot_id'))

    @property
    def profile_revision(self) -> str:
        return self.require_value('profile_revision')

    @property
    def identity(self) -> dict[str, Any]:
        return self.require_value('identity')

    @property
    def subsystems(self) -> dict[str, Any]:
        return self.require_value('subsystems')

    @property
    def crane(self) -> dict[str, Any] | None:
        """Declared crane subsystem, when present; not a runtime capability proof."""
        return self.subsystems.get('crane')

    @property
    def sensors(self) -> list[dict[str, Any]]:
        return self.require_value('sensors')

    @property
    def attachments(self) -> dict[str, dict[str, Any]]:
        return self.require_value('attachments')

    @property
    def carriers(self) -> dict[str, dict[str, Any]]:
        """Declared carrier attachments only; not the robot's active carrier."""
        return {key: value for key, value in self.attachments.items()
                if value.get('type') in ('flat_platform', 'bucket')
                and 'payload_carrier' in value.get('roles', [])
                and 'carrier_properties' in value}

    @property
    def supply_connections(self) -> list[dict[str, Any]]:
        """Declared power relationships, not live availability or admission."""
        return self.get_value('power_system.supply_connections') or []

    @property
    def compute_systems(self) -> list[dict[str, Any]]:
        return self.require_value('compute_systems')

    @property
    def motion_limits(self) -> dict[str, Any] | None:
        return self.get_value('base_motion_limits')

    def check_local(self) -> ValidationReport:
        """Check source and consumer references without a capabilities companion."""
        return RobotProfileValidator().check(self.to_dict())

    def check_consistency(self, capabilities: Mapping[str, Any]) -> ValidationReport:
        """Cross-document checks are explicit; validate() remains structural."""
        return RobotProfileValidator().check(self.to_dict(), capabilities=capabilities)
