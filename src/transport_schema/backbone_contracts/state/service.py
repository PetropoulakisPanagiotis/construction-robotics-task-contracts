"""
Explicit, ordered snapshot persistence; no robot connection.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from ..constants import PROFILE_REVISION_FIELD, ROBOT_ID_FIELD

from ..errors import ConfigurationError, ContractValidationError, SnapshotConflictError
from ..models.robot_state import RobotState
from ..storage.json_store import JsonStore
from ..storage.profile_repository import ProfileRepository
from ..storage.registry_paths import RegistryPaths, safe_identifier
from ..validation.robot_state_validator import RobotStateValidator, StateContext


class RobotStateService:
    """
    Accept externally supplied full snapshots, never manufacture observations.

    Registered operation loads the exact referenced profile-context revision
    before persistence. An accepted state updates runtime/, NOT the registry.

    The profile-context repository is an offline adapter until robot_profile
    is implemented. It is not proof of the actual installed hardware.

    NOTE: robot_id=None works for constructing an unregistered service and
          potentially reading a snapshot, but not for accepting and saving new snapshots through accept().
    """
    def __init__(self, path: str | Path, *, store: JsonStore | None = None,
                 repository: ProfileRepository | None = None,
                 robot_id: str | None = None):

        self.path = Path(path)
        self.store = store if store is not None else JsonStore(RobotStateValidator())

        self.repository = repository
        self.robot_id = safe_identifier(robot_id) if robot_id is not None else None

        if (repository is None) != (robot_id is None):
            raise ValueError('repository and robot_id must be configured together')

    @classmethod
    def for_registered_robot(cls, root: Path | str, robot_id: str) -> 'RobotStateService':
        paths = RegistryPaths(Path(root))

        return cls(paths.latest_robot_state(robot_id), repository=ProfileRepository(root), robot_id=robot_id)

    def _context(self, data: dict, supplied: StateContext | None = None) -> StateContext:
        """
            Prepare context
        """
        context = supplied
        if context is None:
            validator = self.store.validator
            context = validator.make_context() if isinstance(validator, RobotStateValidator) else StateContext()
        if self.repository is None:
            return context

        if data[ROBOT_ID_FIELD] != self.robot_id:
            raise ConfigurationError('Snapshot robot ID does not match registered state store')

        profile = self.repository.revision(self.robot_id,data[PROFILE_REVISION_FIELD])
        if context.profile is not None and context.profile.data != profile.data:
            raise ConfigurationError('Explicit context does not match exact registered revision')

        if context.expected_robot_id not in (None,self.robot_id):
            raise ConfigurationError('Unexpected robot identity in validation context')

        return replace(context, profile=profile, expected_robot_id=self.robot_id)

    def current(self) -> RobotState | None:
        """
            Read and validate latest and return
        """
        if not self.path.exists():
            return None

        # Read once: do not accidentally validate one revision and then return #
        # another if a concurrent writer replaces latest.json between reads.   #
        data = self.store.read(self.path,validate=False)

        context = self._context(data)
        report = self.store.validator.check(data,context=context)
        if not report.valid:
            raise ContractValidationError(report)

        return RobotState.from_dict(data,validator=self.store.validator, context=context)

    def accept(self, state: RobotState, *, context: StateContext | None = None) -> RobotState:
        """
            Read/validate and write robot state as the latest
        """
        if self.repository is None:
            raise ConfigurationError('Registered acceptance requires a profile repository; '
                                     'use for_registered_robot()')

        # Do not accept an instance that fails its own previously bound checks #
        state.assert_valid()
        data = state.to_dict()

        effective = self._context(data,context)

        # Registered acceptance is the sole public snapshot-commit operation.  #
        # Hold the stable sidecar lock across reading previous state, ordering #
        # validation, and atomic replacement, including concurrent writers.    #
        with self.store._locked(self.path):
            previous = self.store.read(self.path, validate=False) if self.path.exists() else None
            checked = replace(effective, previous=previous)

            # Compared to previous sequence #
            report = self.store.validator.check(data, context=checked)

            if not report.valid:
                if any(f.code in ("STATE.STALE_SEQUENCE", "STATE.TIME_REGRESSION",
                                  "STATE.PREVIOUS_ID_MISMATCH") for f in report.findings):
                    raise SnapshotConflictError(str(report))

                raise ContractValidationError(report)

            # Save it as latest #
            self.store._write_atomic(self.path, data)

        return RobotState.from_dict(data, validator=self.store.validator, context=effective)
