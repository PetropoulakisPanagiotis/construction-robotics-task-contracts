"""
Deterministic filesystem paths.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Final

from ..types.enums import EntityKind

REGISTRY_IDENTIFIER_PATTERN: Final[re.Pattern[str]] = re.compile(r"[A-Za-z0-9_-]+\Z")

def safe_identifier(identifier: str) -> str:
    if not isinstance(identifier, str) or not REGISTRY_IDENTIFIER_PATTERN.fullmatch(identifier):
        raise ValueError(f"Invalid registry identifier: {identifier!r}")

    return identifier

@dataclass(frozen=True)
class RegistryPaths:
    root: Path

    @property
    def robots(self) -> Path:
        return Path(self.root) / 'registry' / 'robots'

    @property
    def robot_states(self) -> Path:
        return Path(self.root) / 'runtime' / 'robot_state'

    def active_profile(self, robot_id: str) -> Path:
        return self.robots / safe_identifier(robot_id) / 'profile.json'

    def profile_revision(self, robot_id: str, revision: str) -> Path:
        return (self.robots / safe_identifier(robot_id) / 'history' /
                f'profile_{safe_identifier(revision)}.json')

    # Path of hash #
    def profile_digest(self, robot_id: str, revision: str) -> Path:
        return self.profile_revision(robot_id, revision).with_suffix('.sha256')

    # Path of a lock #
    def profile_lock(self, robot_id: str) -> Path:
        return self.robots / safe_identifier(robot_id) / '.profile-registry.lock'

    def latest_robot_state(self, robot_id: str) -> Path:
        return self.robot_states / safe_identifier(robot_id) / 'latest.json'

    # Create a path for IDs #
    def allocated_ids(self, kind: str) -> Path:
        try:
            kind = EntityKind(kind).value
        except (ValueError, TypeError) as exc:
            raise ValueError('Only execution, command and task identities may be created here') from exc

        return Path(self.root) / 'registry' / 'allocated_ids' / kind
