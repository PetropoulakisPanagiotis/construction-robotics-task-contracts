"""Schema-backed verification_policy document; runtime trust remains external."""
from __future__ import annotations

from .schema_contract import SchemaContract


class VerificationPolicy(SchemaContract):
    schema_name = 'verification_policy.schema.json'

    @property
    def requirements(self) -> list[dict]:
        return self.get_value('requirements') or []

    @property
    def gates(self) -> list[dict]:
        return self.get_value('gates') or []

    def check_consistency(self, task, rules):
        """Resolve referenced enabled checks and gates without runtime attestation."""
        from ..validation.verification_policy_validator import VerificationPolicyValidator
        return VerificationPolicyValidator().check(self.to_dict(), task, rules=rules)
