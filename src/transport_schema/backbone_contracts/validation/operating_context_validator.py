"""Revision-bound operating permissions, separate from physical robot inventory."""
from __future__ import annotations

from typing import Any, Mapping

from ..types.enums import Severity
from .environment_checks import check_robot_zone_refs
from .result import ValidationReport
from .schema_validator import SchemaValidator


class RobotOperatingContextValidator:
    def __init__(self, schema_validator: SchemaValidator | None = None):
        self.schema_validator = schema_validator or SchemaValidator()

    def check(self, value: Mapping[str, Any], *, profile: Mapping[str, Any] | None = None,
              semantic_zones: Mapping[str, Any] | None = None) -> ValidationReport:
        report = self.schema_validator.check(value, 'robot_operating_context.schema.json')
        if not report.valid:
            return report
        if profile is not None:
            for field in ('robot_id', 'profile_revision'):
                if value[field] != profile.get(field):
                    report.add('consistency', Severity.ERROR.value, 'OPERATING_CONTEXT.REVISION',
                               f'{field} does not match robot profile', field, True)
        if semantic_zones is not None:
            for message in check_robot_zone_refs(value['robot_id'], dict(value), dict(semantic_zones)):
                report.add('consistency', Severity.ERROR.value, 'OPERATING_CONTEXT.ZONE',
                           message, blocking=True)
        return report
