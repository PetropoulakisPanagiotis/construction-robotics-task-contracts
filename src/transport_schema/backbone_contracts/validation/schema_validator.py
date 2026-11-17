"""
Structural validation only; no semantic inference or defaults.
"""
from __future__ import annotations

from typing import Any, Mapping

from ..types.enums import Severity

from ..schema_registry import SchemaRegistry
from .result import ValidationReport


class SchemaValidator:
    def __init__(self, schemas: SchemaRegistry | None = None):
        self.schemas = schemas or SchemaRegistry()

    def check(self, value: Mapping[str, Any],
              schema_name: str) -> ValidationReport:
        """
            Check schemas and return a report
        """

        report = ValidationReport()
        if not isinstance(value, dict):
            report.add("structure", Severity.ERROR.value, "DOC.NOT_OBJECT",
                       "Expected a JSON object", blocking=True)
            return report

        for error in self.schemas.validate_errors(value, schema_name):
            path = ".".join(str(p) for p in error.absolute_path)
            report.add("structure", Severity.ERROR.value, f"SCHEMA.{str(error.validator).upper()}",
                       error.message, path=path, blocking=True)
        return report
