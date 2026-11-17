"""Separately revisioned robot operating permissions; not runtime authorization."""
from __future__ import annotations

from typing import Any, Mapping

from ..types.identifiers import RobotId
from ..validation.operating_context_validator import RobotOperatingContextValidator
from ..validation.result import ValidationReport
from .schema_contract import SchemaContract


class RobotOperatingContext(SchemaContract):
    schema_name = 'robot_operating_context.schema.json'

    @property
    def robot_id(self) -> RobotId:
        return RobotId(self.require_value('robot_id'))

    @property
    def profile_revision(self) -> str:
        return self.require_value('profile_revision')

    @property
    def revision(self) -> str:
        return self.require_value('revision')

    @property
    def allowed_room_refs(self) -> list[str]:
        return self.require_value('allowed_room_refs')

    @property
    def authorized_zone_refs(self) -> list[str]:
        return self.require_value('authorized_zone_refs')

    def check_consistency(self, *, profile: Mapping[str, Any] | None = None,
                          semantic_zones: Mapping[str, Any] | None = None) -> ValidationReport:
        if profile is None and semantic_zones is None:
            raise ValueError('Supply a profile and/or semantic zones for consistency checks')
        return RobotOperatingContextValidator().check(
            self.to_dict(), profile=profile, semantic_zones=semantic_zones,
        )
