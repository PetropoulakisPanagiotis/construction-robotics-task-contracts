"""Offline CLI adapter for environment_resource contracts."""
from __future__ import annotations

import argparse
from typing import Any

from ..models.environment_resource import EnvironmentResource
from ..validation.document_validator import RelatedDocumentValidator
from .schema_documents import SchemaDocumentCliHandler


class EnvironmentResourceCliHandler(SchemaDocumentCliHandler):
    """Keep contract-specific candidate resolution outside the shared editor."""

    contract_type = 'environment_resource'

    def add_domain_arguments(self, command: str, parser: argparse.ArgumentParser) -> None:
        if command == 'resolve':
            parser.add_argument('--asset-ref', required=True)

    def resolve_candidates(self, model: EnvironmentResource,
                           validator: RelatedDocumentValidator,
                           args: argparse.Namespace) -> dict[str, Any]:
        return {'resource_ref': model.resource_ref(args.asset_ref),
                'environment_revision': model.revision,
                'asset': model.assets[args.asset_ref]}
