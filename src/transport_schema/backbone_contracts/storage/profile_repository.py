"""
Local, integrity-checked registry of *offline profile contexts*.

This is not a canonical robot_profile contract or hardware attestation. Registration
creates a new immutable revision (exclusive file creation); activation is an
explicit separate operation. A per-revision SHA-256 sidecar detects unexpected
changes to the historical record on subsequent reads.
"""
from __future__ import annotations

from typing import Mapping, Any, Iterator, Final
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import os
import re
import fcntl

from ..constants import PROFILE_REVISION_FIELD, ROBOT_ID_FIELD

from ..errors import ConfigurationError
from ..validation.robot_state_validator import RobotStateProfileContext
from .json_codec import strict_json_dumps, strict_json_loads
from .json_store import JsonStore
from .registry_paths import RegistryPaths, safe_identifier

SHA256_HEX_PATTERN: Final[re.Pattern[str]] = re.compile(r'[0-9a-f]{64}\Z')


class ProfileRepository:
    def __init__(self, root: str | Path):
        self.paths = RegistryPaths(Path(root))

    def _approved(self, path: Path) -> Path:
        """
            File path inside allowed robot-registry dir (does not check if file already exists!)
        """
        path = path.resolve(strict=False)
        base = self.paths.robots.resolve(strict=False)

        if not path.is_relative_to(base):
            raise ConfigurationError('Profile path escapes approved registry directory')

        return path

    @contextmanager
    def _lock(self, robot_id: str) -> Iterator[None]:
        lockfile = self._approved(self.paths.profile_lock(robot_id))
        lockfile.parent.mkdir(parents=True, exist_ok=True)

        with lockfile.open('a+b') as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    @staticmethod
    def _write_exclusive(path: Path, payload: bytes) -> None:
        """
        O_EXCL prevents replacing historical records
        """
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())

    def register_revision(self, value: RobotStateProfileContext | Mapping[str, Any]) -> RobotStateProfileContext:
        """
        Register a NEW revision only; never silently overwrite an existing ID.

        If a write fails between the document and sidecar (sha), subsequent reads fail
        closed and the incomplete revision requires administrative repair.
        """
        profile = (value if isinstance(value, RobotStateProfileContext)
                   else RobotStateProfileContext.from_dict(value))

        robot_id = safe_identifier(profile.data[ROBOT_ID_FIELD])
        revision = safe_identifier(profile.data[PROFILE_REVISION_FIELD])

        # Paths #
        path = self._approved(self.paths.profile_revision(robot_id, revision))
        digest_path = self._approved(self.paths.profile_digest(robot_id, revision))

        # Create data #
        payload = strict_json_dumps(profile.data).encode('utf-8')
        digest = sha256(payload).hexdigest()

        with self._lock(robot_id):
            if path.exists() or digest_path.exists() or path.is_symlink() or digest_path.is_symlink():
                raise FileExistsError(f'Profile revision already reserved: {robot_id}/{revision}')

            path.parent.mkdir(parents=True, exist_ok=True)

            self._write_exclusive(path, payload)
            self._write_exclusive(digest_path, (digest + '\n').encode('ascii'))

            dir_fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)

        return profile

    def revision(self, robot_id: str, revision: str) -> RobotStateProfileContext:
        """
            Load an exact historical revision and verify its stored digest.
        """
        robot_id = safe_identifier(robot_id)
        revision = safe_identifier(revision)

        path = self._approved(self.paths.profile_revision(robot_id, revision))
        digest_path = self._approved(self.paths.profile_digest(robot_id, revision))

        raw = path.read_bytes()  # Deliberately raises if unregistered.

        # Read path #
        try:
            expected = digest_path.read_text(encoding='ascii').strip()
        except FileNotFoundError as exc:
            raise ConfigurationError(f'Registered revision has no integrity digest: {robot_id}/{revision}') from exc

        # Valid paths and hash for digest #
        if not SHA256_HEX_PATTERN.fullmatch(expected) or sha256(raw).hexdigest() != expected:
            raise ConfigurationError(f'Historical profile revision integrity failure: {robot_id}/{revision}')

        profile = RobotStateProfileContext.from_dict(strict_json_loads(raw.decode('utf-8')))
        if profile.data[ROBOT_ID_FIELD] != robot_id or profile.data[PROFILE_REVISION_FIELD] != revision:
            raise ConfigurationError('Registered profile identity/revision does not match its path')

        return profile

    def activate(self, robot_id: str, revision: str) -> RobotStateProfileContext:
        """
        Explicitly set the active view after validating the registered revision.
        """

        robot_id = safe_identifier(robot_id)
        revision = safe_identifier(revision)

        with self._lock(robot_id):
            profile = self.revision(robot_id, revision)

            path = self._approved(self.paths.active_profile(robot_id))

            # Update the current valid #
            JsonStore._write_atomic(path, profile.data)

        return profile

    def active(self, robot_id: str) -> RobotStateProfileContext:
        """
        Never trust the active copy without checking its historical revision.
        """

        robot_id = safe_identifier(robot_id)
        path = self._approved(self.paths.active_profile(robot_id))

        profile = RobotStateProfileContext.load(path)
        if profile.data[ROBOT_ID_FIELD] != robot_id:
            raise ConfigurationError('Active profile robot ID mismatch')

        # Get an active revision #
        historical = self.revision(robot_id, profile.data[PROFILE_REVISION_FIELD])
        if historical.data != profile.data:
            raise ConfigurationError('Active profile differs from registered historical revision')

        return historical
