"""Schema-backed issue_policies document; runtime trust remains external."""
from __future__ import annotations

from .schema_contract import SchemaContract


class IssuePolicies(SchemaContract):
    schema_name = 'issue_policies.schema.json'

    def check_local(self):
        """Reject repeated issue policy codes, which would make responses ambiguous."""
        from ..types.enums import Severity
        from ..validation.result import ValidationReport
        report = ValidationReport()
        codes = [p['issue_code'] for p in self.to_dict().get('policies', [])]
        if len(codes) != len(set(codes)):
            report.add('local', Severity.ERROR.value, 'ISSUE.DUPLICATE_CODE',
                       'Issue policy code must be unique', blocking=True)
        return report
