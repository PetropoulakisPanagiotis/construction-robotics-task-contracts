"""Byte-preserving offline draft snapshots with hash-checked restoration.

These are local backups, not robot-state acceptance or authenticated evidence.
Registered revisions remain owned by the immutable ContractRepository.
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4
from typing import Any

from ..errors import ContractValidationError
from .json_codec import strict_json_loads
from .json_store import JsonStore


class DocumentSnapshots:
    """Keep local snapshots beside a draft, outside the contract registry."""

    def __init__(self, contract_type: str, validator: Any, *, context: Any = None):
        self.contract_type = contract_type
        self.validator = validator
        self.context = context
        self.store = JsonStore(validator)

    @staticmethod
    def directory(path: Path) -> Path:
        return path.with_name(path.name + '.snapshots')

    def snapshot_locked(self, path: Path) -> dict[str, Any]:
        """Snapshot under an existing JsonStore lock (or before standalone edits)."""
        JsonStore._require_offline_edit_target(path)
        payload = path.read_bytes()
        # Preserve even damaged drafts; only restore validates JSON and the contract. #
        digest = hashlib.sha256(payload).hexdigest()
        created = datetime.now(timezone.utc).isoformat()
        snapshot_id = (datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
                       + '-' + uuid4().hex[:12])
        folder = self.directory(path)
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if folder.is_symlink():
            raise ValueError('Snapshot directory may not be a symlink')
        snapshot_path = folder / (snapshot_id + '.json')
        metadata_path = folder / (snapshot_id + '.meta')
        metadata = {'snapshot_id': snapshot_id, 'contract_type': self.contract_type,
                    'source_name': path.name, 'sha256': digest, 'created_at': created,
                    'purpose': 'OFFLINE_BACKUP_NOT_EXECUTION_EVIDENCE'}
        try:
            with snapshot_path.open('xb') as handle:
                os.chmod(snapshot_path, 0o600)
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            with metadata_path.open('x', encoding='utf-8') as handle:
                os.chmod(metadata_path, 0o600)
                json.dump(metadata, handle, indent=2, allow_nan=False)
                handle.write('\n')
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(snapshot_path, 0o400)
            os.chmod(metadata_path, 0o400)
        except Exception:
            snapshot_path.unlink(missing_ok=True)
            metadata_path.unlink(missing_ok=True)
            raise
        return metadata

    def snapshot(self, path: Path) -> dict[str, Any]:
        with self.store._locked(path):
            return self.snapshot_locked(path)

    def _read(self, path: Path, snapshot_id: str, *, parse: bool = True) -> tuple[dict[str, Any], dict[str, Any] | None]:
        if not snapshot_id or any(char not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-' for char in snapshot_id):
            raise ValueError('Invalid snapshot identifier')
        folder = self.directory(path)
        if folder.is_symlink():
            raise ValueError('Snapshot directory may not be a symlink')
        snapshot_path = folder / (snapshot_id + '.json')
        metadata_path = folder / (snapshot_id + '.meta')
        if snapshot_path.is_symlink() or metadata_path.is_symlink():
            raise ValueError('Snapshot files may not be symlinks')
        metadata = json.loads(metadata_path.read_text(encoding='utf-8'))
        if (metadata.get('snapshot_id') != snapshot_id
                or metadata.get('contract_type') != self.contract_type
                or metadata.get('source_name') != path.name):
            raise ValueError('Snapshot identity/family/source mismatch')
        payload = snapshot_path.read_bytes()
        if hashlib.sha256(payload).hexdigest() != metadata.get('sha256'):
            raise ValueError('Snapshot digest mismatch; refusing restore')
        return metadata, strict_json_loads(payload.decode('utf-8')) if parse else None

    def list(self, path: Path) -> list[dict[str, Any]]:
        folder = self.directory(path)
        if not folder.is_dir() or folder.is_symlink():
            return []
        records = []
        for item in sorted(folder.glob('*.meta')):
            metadata, _ = self._read(path, item.stem, parse=False)
            records.append(metadata)
        return records

    def restore(self, path: Path, snapshot_id: str, *, output: Path | None = None) -> dict[str, Any]:
        target = output if output is not None else path
        JsonStore._require_offline_edit_target(target)
        if output is not None and output.resolve() == path.resolve():
            raise ValueError('Omit --output for in-place restoration')
        metadata, document = self._read(path, snapshot_id)
        report = self.validator.check(document, context=self.context)
        if not report.valid:
            raise ContractValidationError(report)
        if output is not None:
            self.store.save(output, document, context=self.context)
            return {'path': str(output), 'restored_from': snapshot_id,
                    'validation_scope': 'DOMAIN_VALIDATED', 'runtime_admission': 'NOT_ASSESSED'}
        with self.store._locked(path):
            # Re-check original snapshot after locking, before altering the file. #
            self._read(path, snapshot_id)
            had_previous = path.exists()
            if had_previous:
                self.snapshot_locked(path)
            self.store._write_atomic(path, document)
        return {'path': str(path), 'restored_from': metadata['snapshot_id'],
                'previous_document_snapshotted': had_previous,
                'runtime_admission': 'NOT_ASSESSED'}
