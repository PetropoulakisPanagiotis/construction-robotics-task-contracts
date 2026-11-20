"""Structural and cross-file robot-profile/capability checks, never hardware approval."""
from __future__ import annotations

from typing import Any, Mapping

from ..types.enums import Severity
from .profile_checks import cross_check
from .power_checks import power_connection_issues
from .result import ValidationReport
from .schema_validator import SchemaValidator


class RobotProfileValidator:
    def __init__(self, schema_validator: SchemaValidator | None = None):
        self.schema_validator = schema_validator or SchemaValidator()

    def check(self, profile: Mapping[str, Any], *,
              capabilities: Mapping[str, Any] | None = None) -> ValidationReport:
        report = self.schema_validator.check(profile, 'robot_profile.schema.json')
        if not report.valid:
            return report

        power = profile.get('power_system') or {}
        sources = ([item['battery_id'] for item in power.get('battery_packs', [])] +
                   [item['source_id'] for item in power.get('external_power_sources', [])])
        subsystems = profile['subsystems']
        consumers = {'base'} if 'base' in subsystems else set()
        if 'manipulator' in subsystems:
            consumers.add(subsystems['manipulator']['manipulator_id'])
        for code, message, path in power_connection_issues(
                sources, consumers, power.get('supply_connections', []),
                source_path='power_system', connections_path='power_system.supply_connections'):
            report.add('consistency', Severity.ERROR.value, code, message,
                       path, blocking=True)

        crane = subsystems.get('crane')
        for owner, subsystem in (('crane', crane), ('manipulator', subsystems.get('manipulator'))):
            if not subsystem or 'joint_definitions' not in subsystem:
                continue
            declared = subsystem['joint_definitions']
            names = [joint['joint_name'] for joint in declared]
            if len(names) != len(set(names)):
                report.add('consistency', Severity.ERROR.value, 'PROFILE.DUPLICATE_JOINT',
                           f'{owner}: repeated joint_name', f'subsystems.{owner}.joint_definitions', True)
            if owner == 'manipulator' and subsystem.get('joint_names') is not None:
                if set(names) != set(subsystem['joint_names']):
                    report.add('consistency', Severity.ERROR.value, 'PROFILE.JOINT_INVENTORY',
                               'Manipulator joint_names and joint_definitions disagree',
                               'subsystems.manipulator.joint_definitions', True)
        if capabilities is None:
            return report
        capability_report = self.schema_validator.check(capabilities, 'capabilities.schema.json')
        report.extend(capability_report)
        if not report.valid:
            return report

        for message in cross_check(dict(profile), dict(capabilities)):
            report.add('consistency', Severity.ERROR.value, 'PROFILE.REFERENCE',
                       message, blocking=True)
        return report
