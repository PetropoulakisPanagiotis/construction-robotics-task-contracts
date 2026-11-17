"""Offline CLI adapter for spatial registration; no acceptance of untrusted evidence."""
from __future__ import annotations

from ..models.spatial_registration import SpatialRegistration
from ..validation.document_validator import RelatedDocumentValidator
from .schema_documents import SchemaDocumentCliHandler


class SpatialRegistrationCliHandler(SchemaDocumentCliHandler):
    contract_type = 'spatial_registration'

    def resolve_candidates(self, model: SpatialRegistration,
                           validator: RelatedDocumentValidator, args):
        return {'registration_id': model.registration_id, 'revision': model.revision,
                'source': model.to_dict()['source'], 'target': model.to_dict()['target'],
                'registration_usable': False, 'reason': 'No independent trusted registration attestation'}
