"""
Shared source-provider results and availability exceptions (no provider imports).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Mapping, Protocol

class SourceUnavailable(Exception):
    """
    An authorized source could not provide a usable candidate.
    """


@dataclass(frozen=True)
class SourceValue:
    value: Any      # Val
    provenance: str # Where it came from


@dataclass(frozen=True)
class SourceDiagnostic:
    """Provider/contract audit result; the shared checker owns the report."""
    code: str
    path: str
    message: str


class SourceSchemaIndex(Protocol):
    def accepts(self, path: str, value: Any) -> bool: ...


@dataclass(frozen=True)
class ProviderDefinition:
    """Reviewed implementation and its configuration/audit hooks."""
    method: str
    handler: Callable[..., SourceValue]
    validate_definition: Callable[[Mapping[str, Any]], None] | None = None
    audit_definition: Callable[[Mapping[str, Any], SourceSchemaIndex, str],
                               tuple[SourceDiagnostic, ...]] | None = None
