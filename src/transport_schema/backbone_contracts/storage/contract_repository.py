"""Revision-bound offline documents using the existing validated JsonStore.

No active deployment profile is selected here. Each document must be admitted and
bound to its exact revision separately before any execution is considered.
"""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Any, Mapping

from ..storage.registry_paths import safe_identifier
from ..storage.json_codec import strict_json_dumps
from ..models.schema_contract import SchemaBindingValidator
from .json_store import JsonStore


class ContractRepository:
    """Store schema-validated immutable revisions without implicitly activating them.

    Cross-document checks are the calling service's separate responsibility;
    never use a successful register_revision as permission to move a robot.
    For documents lacking a revision, the SHA-256 content digest is the
    registry version identifier, NOT a claimed domain revision.
    """

    def __init__(self, root: str | Path, document_type: str, schema_name: str,
                 *, identity_field: str | None, revision_field: str | None,
                 fixed_identity: str | None = None):
        if (identity_field is None) == (fixed_identity is None):
            raise ValueError('Specify exactly one of identity_field or fixed_identity')
        self.root = Path(root).resolve()
        self.document_type = safe_identifier(document_type)
        self.identity_field = identity_field
        self.revision_field = revision_field
        self.fixed_identity = safe_identifier(fixed_identity) if fixed_identity else None
        self.store = JsonStore(SchemaBindingValidator(schema_name))

    def document_key(self, document: Mapping[str, Any]) -> tuple[str, str]:
        """Extract the exact registry key without altering the JSON contract."""
        identity = self.fixed_identity if self.fixed_identity else document[self.identity_field]
        if self.revision_field is None:
            revision = sha256(strict_json_dumps(document).encode('utf-8')).hexdigest()
        else:
            revision = document[self.revision_field]
        if isinstance(revision, bool) or not isinstance(revision, (str, int)):
            raise ValueError('Revision must be a string or integer')
        return safe_identifier(identity), safe_identifier(str(revision))

    def _path(self, identity: str, revision: str) -> Path:
        identity = safe_identifier(identity)
        revision = safe_identifier(str(revision))
        path = self.root / self.document_type / identity / f'{revision}.json'
        if not path.resolve(strict=False).is_relative_to(self.root):
            raise ValueError('Revision path escapes configured registry')
        for part in (path, path.parent, path.parent.parent):
            if part.is_symlink():
                raise ValueError('Symlinked registry path is not permitted')
        return path

    def register_revision(self, document: Mapping[str, Any]) -> Path:
        identity, revision = self.document_key(document)
        return self.store.save(self._path(identity, revision), document, overwrite=False)

    def revision(self, identity: str, revision: str) -> dict[str, Any]:
        result = self.store.read(self._path(identity, revision))
        if self.document_key(result) != (identity, str(revision)):
            raise ValueError('Registered contract identity/revision mismatch')
        return result

    def list_revisions(self, identity: str) -> list[str]:
        """List explicitly registered versions; no implicit 'latest' selection."""
        folder = self._path(identity, '_placeholder').parent
        if not folder.exists():
            return []
        return sorted(path.stem for path in folder.glob('*.json')
                      if not path.is_symlink() and path.is_file())
