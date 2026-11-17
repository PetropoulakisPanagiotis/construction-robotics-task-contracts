"""
Restricted status-note lookup (not an arbitrary file-reference resolver).
"""
from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Any, Mapping, Final

from ...errors import DocumentParseError
from ...storage.json_codec import strict_json_loads
from ..source_types import SourceValue, SourceUnavailable

MAX_NOTE_BYTES: Final[int] = 16_384 # Status-notes files up to 16 KiB


def file_lookup(*, definition: Mapping[str, Any], source_id: str, doc: Mapping[str, Any],
                registry_root: Path | str | None, audit_suffix: str) -> SourceValue:
    if registry_root is None:
        raise SourceUnavailable('Explicit registry root not configured')

    relative = Path(definition['path'])
    registry = Path(registry_root) / 'registry'
    file = registry / relative

    try:
        if not file.resolve().is_relative_to(registry.resolve()):
            raise SourceUnavailable('File escapes approved registry root')

        current = registry
        for component in relative.parts:
            current = current / component
            if current.is_symlink():
                raise SourceUnavailable('Symlinked note file/directory is not accepted')

        if not file.is_file():
            raise SourceUnavailable('Configured status-note file does not exist')

        if file.stat().st_size > MAX_NOTE_BYTES:
            raise SourceUnavailable('Status-note file exceeds maximum size')

        raw = file.read_bytes()
        if len(raw) > MAX_NOTE_BYTES:
            raise SourceUnavailable('Status-note file exceeds maximum size')

        value = strict_json_loads(raw.decode('utf-8'))

    except (OSError, UnicodeError, DocumentParseError) as exc:
        raise SourceUnavailable(f'Status-note file unavailable or invalid: {exc}') from exc

    field = definition['field']
    if set(value) != {field} or not isinstance(value[field], str) or not value[field].strip():
        raise SourceUnavailable('Status-note file requires exactly one non-empty status_message string')

    return SourceValue(value[field],
                       f'FILE_LOOKUP:{source_id}:{relative.as_posix()}:sha256={sha256(raw).hexdigest()}{audit_suffix}')
