"""
Reviewed robot profile lookup provider (metadata, never a live observation).
"""
from __future__ import annotations

from typing import Any, Mapping
from pathlib import Path

from ...constants import PROFILE_REVISION_FIELD, ROBOT_ID_FIELD

from ...base import get_path
from ...errors import ConfigurationError
from ...storage.profile_repository import ProfileRepository
from ...storage.registry_paths import safe_identifier
from ..source_types import SourceValue, SourceUnavailable


def registry_lookup(*, definition: Mapping[str, Any], source_id: str,
                    doc: Mapping[str, Any], registry_root: Path | str | None,
                    audit_suffix: str) -> SourceValue:

    # Only the active #
    if definition.get('provider') != 'ACTIVE_PROFILE_CONTEXT' or definition.get('target_path') != PROFILE_REVISION_FIELD:
        raise ConfigurationError('Unregistered profile registry lookup')

    if registry_root is None:
        raise SourceUnavailable('Explicit registry root not configured')
    try:
        robot_id = safe_identifier(get_path(doc, ROBOT_ID_FIELD))
        profile = ProfileRepository(registry_root).active(robot_id)

    except (ValueError, OSError, ConfigurationError) as exc:
        raise SourceUnavailable(f'Active profile context unavailable: {exc}') from exc

    return SourceValue(profile.data[PROFILE_REVISION_FIELD],
                       f'REGISTRY_LOOKUP:{source_id}/ACTIVE_PROFILE_CONTEXT/{robot_id}{audit_suffix}')
