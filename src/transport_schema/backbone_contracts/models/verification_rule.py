"""Verification criteria and candidate providers; evidence determines outcomes."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Mapping, Sequence

from ..resolution.providers.verification import enabled_rules, resolve_rule
from ..types.enums import TaskFamily
from ..types.identifiers import VerificationRuleId
from ..validation.result import ValidationReport
from ..validation.verification_rule_validator import VerificationRuleValidator
from ..verification.evidence import PhaseVerification, verify_phase
from .schema_contract import SchemaContract


class VerificationRule(SchemaContract):
    schema_name = 'verification_rule.schema.json'

    @property
    def verification_rule_id(self) -> VerificationRuleId:
        return VerificationRuleId(self.require_value('verification_rule_id'))

    @property
    def task_type(self) -> TaskFamily:
        return TaskFamily(self.require_value('task_type'))

    @property
    def enabled_checks(self) -> dict[str, dict[str, dict]]:
        return enabled_rules(self.to_dict())

    def check_consistency(self, capabilities: Mapping[str, Any]) -> ValidationReport:
        return VerificationRuleValidator().check(self.to_dict(), capabilities=capabilities)

    def candidates(self, capabilities: Mapping[str, Any]) -> dict[str, dict[str, list[dict]]]:
        """Return provider declarations, never provider health or check PASS."""
        results = resolve_rule(capabilities.get('capability_profiles', {}), self.to_dict())
        return {phase: {check: [provider.as_dict() for provider in candidates]
                        for check, candidates in checks.items()}
                for phase, checks in results.items()}

    def verify_phase(self, capabilities: Mapping[str, Any], *, phase: str,
                     task_id: str, task_revision: str, execution_id: str, robot_id: str,
                     expected: Mapping[str, Any], observations: Sequence[Mapping[str, Any]],
                     now: datetime, max_age_s: float,
                     trusted_evidence_ids: frozenset[str]) -> PhaseVerification:
        """Delegate to the evidence evaluator; JSON declarations never prove PASS."""
        return verify_phase(self.to_dict(), capabilities, phase=phase,
                            task_id=task_id, task_revision=task_revision,
                            execution_id=execution_id, robot_id=robot_id,
                            expected=expected, observations=observations,
                            now=now, max_age_s=max_age_s,
                            trusted_evidence_ids=trusted_evidence_ids)
