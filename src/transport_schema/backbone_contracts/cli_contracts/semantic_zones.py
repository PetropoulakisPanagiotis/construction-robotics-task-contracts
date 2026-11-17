"""Offline CLI adapter for semantic_zones contracts."""
from __future__ import annotations

import argparse
from typing import Any

from ..models.semantic_zones import SemanticZones
from ..validation.document_validator import RelatedDocumentValidator
from .schema_documents import SchemaDocumentCliHandler


class SemanticZonesCliHandler(SchemaDocumentCliHandler):
    """Keep contract-specific candidate resolution outside the shared editor."""

    contract_type = 'semantic_zones'

    def add_domain_arguments(self, command: str, parser: argparse.ArgumentParser) -> None:
        if command == 'resolve':
            parser.add_argument('--zone-ref', required=True)

    def resolve_candidates(self, model: SemanticZones,
                           validator: RelatedDocumentValidator,
                           args: argparse.Namespace) -> dict[str, Any]:
        if validator.resources is None:
            raise ValueError('--resources-dir is required to resolve zone resources')
        return model.candidates(args.zone_ref, validator.resources, validator.registrations)
