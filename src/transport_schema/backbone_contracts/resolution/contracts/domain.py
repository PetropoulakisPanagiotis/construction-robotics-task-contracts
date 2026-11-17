"""Reviewed domain resolution bindings; shared engine owns policies and audit."""
from __future__ import annotations

from typing import Any, Mapping

from ...storage.contract_catalog import CONTRACT_TYPES
from ...validation.result import ValidationReport
from ...schema_registry import SchemaRegistry
from .base import ResolutionContract
from .manifest import load_packaged_manifest


class DomainValidator:
    """Use the same validator as the CLI, including companion-schema checks."""

    def __init__(self, document_type: str, *, schemas: SchemaRegistry):
        self.document_type = document_type
        self.schemas = schemas

    def check(self, document: Mapping[str, Any], *, context: Any = None) -> ValidationReport:
        if context is not None and not isinstance(context, Mapping):
            raise TypeError('Domain resolution context must be companion-document mapping')
        from ...validation.document_validator import RelatedDocumentValidator
        args = dict(context or {})
        return RelatedDocumentValidator(self.document_type, schemas=self.schemas, **args).check(document)


class DomainResolutionContract(ResolutionContract):
    """Task-family dispatch prevents irrelevant rule branches being requested."""

    def skip_rule(self, path: str, candidate: dict[str, Any], context: Any) -> bool:
        if self.document_type != 'verification_rule':
            return False
        family = candidate.get('task_type')
        if path in ('loading', 'delivery'):
            return family != 'transport'
        if path == 'completion':
            return family == 'transport'
        return False


def domain_contract(document_type: str) -> DomainResolutionContract:
    model = CONTRACT_TYPES[document_type][0]
    manifest = load_packaged_manifest(document_type, model.schema_name)
    return DomainResolutionContract(
        document_type=document_type,
        schema_name=model.schema_name,
        rule_modules=manifest.rule_modules,
        validator_factory=lambda *, schemas: DomainValidator(document_type, schemas=schemas),
        sources_schema_name='resolution_sources.schema.json',
        defaults_schema_name='resolution_defaults.schema.json',
        permits_sources=False,
        reviewed_inputs=manifest.reviewed_inputs,
    )
