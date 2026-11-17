"""
Typed exceptions for consumers of the standalone API.
"""
from __future__ import annotations


# SHARED ERRORS: callers can catch ContractError or a specific failure type. #
# Library errors are independent of any particular information contract.     #
class ContractError(Exception):
    """Base library exception."""


# PARSING: reject malformed input before schema or semantic validation. #
class DocumentParseError(ContractError, ValueError):
    """Malformed JSON document (including duplicate keys/nonfinite numbers)."""


# VALIDATION: preserve the structured report for downstream diagnostics. #
class ContractValidationError(ContractError, ValueError):
    def __init__(self, report: object):
        self.report = report
        super().__init__(str(report))


# CONFIGURATION: invalid policies, rules or action/source definitions. #
class ConfigurationError(ContractError, ValueError):
    """Unrecognized policy, invalid rule or misconfigured action."""


# STATE CONFLICT: stale, duplicate or concurrent snapshot modification. #
class SnapshotConflictError(ContractError, ValueError):
    """Duplicate, stale or concurrent snapshot modification."""
