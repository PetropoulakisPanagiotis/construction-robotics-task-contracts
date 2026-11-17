"""Schema-bound review record; identity and approval remain external."""
from __future__ import annotations

from .schema_contract import SchemaContract


class VerificationReview(SchemaContract):
    schema_name = 'verification_review.schema.json'
