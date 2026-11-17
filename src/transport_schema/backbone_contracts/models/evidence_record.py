"""Schema-backed evidence_record document; runtime trust remains external."""
from __future__ import annotations

from .schema_contract import SchemaContract


class EvidenceRecord(SchemaContract):
    schema_name = 'evidence_record.schema.json'
