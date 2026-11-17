"""
Structured validation findings and reports.

A ValidationReport collects machine-readable findings with severity,
blocking status, and diagnostic information.

Two complementary results are provided:
- valid: Whether the report contains any ERROR or blocking finding.
- decision: A three-way assessment (VALID, REVIEW_REQUIRED, REJECTED)
  that preserves uncertainty rather than treating UNKNOWN as PASS.

A valid report may still require review when it contains non-blocking
UNKNOWN findings. Validation does not imply operational readiness.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from ..types.enums import Severity, ValidationDecision


@dataclass(frozen=True)
class Finding:
    stage: str
    severity: Severity | str
    code: str
    message: str
    path: str = ""
    blocking: bool = False

    def __post_init__(self) -> None:
        # One runtime boundary; serialized findings keep the existing strings. #
        object.__setattr__(self, 'severity', Severity(self.severity).value)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ValidationReport:
    """
        Collection of findings
    """
    findings: list[Finding] = field(default_factory=list)

    def add(self, stage: str, severity: Severity | str, code: str,
            message: str, path: str = "", blocking: bool = False) -> None:

        self.findings.append(Finding(stage, severity, code, message, path, blocking))

    @property
    def valid(self) -> bool:
        return not any(f.severity == Severity.ERROR.value or f.blocking for f in self.findings)

    @property
    def decision(self) -> str:
        if any(f.severity == Severity.ERROR.value for f in self.findings):
            return ValidationDecision.REJECTED.value
        if any(f.blocking or f.severity == Severity.UNKNOWN.value for f in self.findings):
            return ValidationDecision.REVIEW_REQUIRED.value

        return ValidationDecision.VALID.value

    def extend(self, other: "ValidationReport") -> None:
        self.findings.extend(other.findings)

    def to_dict(self) -> dict:
        """
            Important meta and findings
        """
        return {"decision": self.decision, "valid": self.valid,
                "findings": [f.to_dict() for f in self.findings]}

    def __str__(self) -> str:
        if not self.findings:
            return ValidationDecision.VALID.value

        return f"{self.decision}: " + "; ".join(
            f"{f.code}({f.path or '<root>'}): {f.message}" for f in self.findings)
