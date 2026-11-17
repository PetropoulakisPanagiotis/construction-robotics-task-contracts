"""Validate verification-rule syntax and potential evidence-provider coverage."""
from __future__ import annotations

from typing import Any, Mapping

from ..types.enums import Severity
from ..resolution.providers.verification import (TASK_CAPABILITY, enabled_rules,
                                                  resolve_rule)
from .profile_checks import check_vocabulary
from .result import ValidationReport
from .schema_validator import SchemaValidator


class VerificationRuleValidator:
    def __init__(self, schema_validator: SchemaValidator | None = None):
        self.schema_validator = schema_validator or SchemaValidator()

    def check(self, rule: Mapping[str, Any], *, capabilities: Mapping[str, Any] | None = None) -> ValidationReport:
        report = self.schema_validator.check(rule, 'verification_rule.schema.json')
        if not report.valid:
            return report
        all_checks = set().union(*check_vocabulary().values())
        for phase, checks in enabled_rules(dict(rule)).items():
            for check_id, config in checks.items():
                if check_id not in all_checks:
                    report.add('consistency', Severity.ERROR.value, 'VERIFICATION.UNKNOWN_CHECK',
                               f'Unknown check: {check_id}', f'{phase}.{check_id}', True)
                if self._unresolved(config):
                    report.add('admission', Severity.UNKNOWN.value, 'VERIFICATION.UNRESOLVED_TOLERANCE',
                               f'{phase}/{check_id}: unresolved required configuration',
                               f'{phase}.{check_id}', True)
        if capabilities is None:
            return report
        task_capability = TASK_CAPABILITY[rule['task_type']]
        cap_profiles = capabilities.get('capability_profiles', {})
        if task_capability not in cap_profiles:
            report.add('consistency', Severity.ERROR.value, 'VERIFICATION.CAPABILITY',
                       f'Missing capability: {task_capability}', blocking=True)
            return report
        candidates = resolve_rule(cap_profiles, dict(rule))
        for phase, checks in candidates.items():
            for check_id, providers in checks.items():
                if not providers:
                    report.add('consistency', Severity.ERROR.value, 'VERIFICATION.NO_PROVIDER',
                               f'No candidate provider for {phase}/{check_id}',
                               f'{phase}.{check_id}', True)
        return report

    @staticmethod
    def _unresolved(value: Any) -> bool:
        if value is None:
            return True
        if isinstance(value, dict):
            return any(VerificationRuleValidator._unresolved(v) for k, v in value.items()
                       if k != 'enabled')
        return False
