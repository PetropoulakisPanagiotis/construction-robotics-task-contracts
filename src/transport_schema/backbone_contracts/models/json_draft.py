"""Strict JSON draft editing when no domain schema exists in this package.

No structural contract claims, cross-file validation or robot admission.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from ..base import ContractModel
from ..storage.json_codec import strict_json_loads
from ..types.enums import Severity
from ..validation.result import ValidationReport


class DraftValidator:
    def check(self, data: Mapping[str, Any], *, context: Any = None) -> ValidationReport:
        report = ValidationReport()
        if not isinstance(data, dict):
            report.add('structure', Severity.ERROR, 'DRAFT.NOT_OBJECT',
                       'Root must be a JSON object', blocking=True)
        else:
            report.add('structure', Severity.UNKNOWN, 'DRAFT.NO_SCHEMA',
                       'No domain JSON Schema; syntax only, not contract validation')
        return report


class JsonDraft(ContractModel):
    """A syntactically safe, untyped draft; never accepted as a domain contract."""

    def __init__(self, data: Mapping[str, Any], *, validator=None,
                 validate: bool = True, source_path: str | Path | None = None,
                 context: Any = None):
        super().__init__(data, validator=validator or DraftValidator(),
                         validate=validate, source_path=source_path, context=context)

    @classmethod
    def load(cls, path: str | Path) -> 'JsonDraft':
        doc = strict_json_loads(Path(path).read_text(encoding='utf-8'))
        return cls(doc, source_path=path)
