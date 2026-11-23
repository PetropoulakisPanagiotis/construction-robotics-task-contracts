"""
Robot-state document with typed subsystem accessors and explicit validation.
"""
from __future__ import annotations

import warnings
from pathlib import Path
from typing import Any, Mapping

from ..types.identifiers import RobotId
from ..types.robot_state import LocalizationStatus
from ..constants import PROFILE_REVISION_FIELD, ROBOT_ID_FIELD

from ..base import ContractModel
from ..storage.json_store import JsonStore
from ..validation.robot_state_validator import RobotStateValidator, StateContext


class RobotState(ContractModel):
    schema_name = 'robot_state.schema.json'

    def __init__(self, data: Mapping[str, Any], *,
                 validator: RobotStateValidator | None = None,
                 validate: bool = True,
                 source_path: str | Path | None = None,
                 context: StateContext | None = None):

        super().__init__(data, validator=validator if validator is not None else RobotStateValidator(),
                         validate=validate, source_path=source_path, context=context)

    #######
    # I/O #
    #######
    @classmethod
    def load(cls, path: str | Path, *, validator: RobotStateValidator | None = None,
             validate: bool = True, context: StateContext | None = None) -> 'RobotState':
        """
            Load from path
        """
        store = JsonStore(validator or RobotStateValidator())
        data = store.read(path, validate=validate, context=context) # And validate

        return cls(data, validator=store.validator, validate=False, source_path=path, context=context)

    def save(self, path: str | Path | None = None, *, overwrite: bool = False,
             context: StateContext | None = None) -> Path:

        """
            Saves and return path
        """
        dest = Path(path) if path is not None else self.source_path
        if dest is None:
            raise ValueError('Target path required for a new document')

        # Which context to use #
        effective = self._effective_context(context)
        result = JsonStore(self._validator).save(dest, self._data, overwrite=overwrite, context=effective)

        # Associate a previously unbound model with the context used for a successful update/save #
        self._bind_after_success(context)
        self.source_path = result

        return result

    #############
    # Accessors #
    #############

    @property
    def robot_id(self) -> RobotId:
        return RobotId(self.require_value(ROBOT_ID_FIELD))

    @property
    def profile_revision(self) -> str:
        return self.require_value(PROFILE_REVISION_FIELD)

    @property
    def sequence(self) -> int:
        return self.require_value('sequence')

    @property
    def timestamp(self) -> str:
        return self.require_value('timestamp')

    @property
    def operational_state(self) -> str:
        return self.require_value('operational_state')

    @property
    def current_execution(self) -> dict[str, Any] | None:
        """Current accepted execution, or None when no run is reserved."""
        return self.get_value('current_execution')

    @property
    def subsystems(self) -> dict[str, Any]:
        return self.require_value('subsystems')

    @property
    def mobile_base(self) -> dict[str, Any] | None:
        return self.get_value('subsystems.mobile_base')

    @property
    def manipulators(self) -> list[dict[str, Any]]:
        return self.get_value('subsystems.manipulators', [])

    @property
    def cranes(self) -> list[dict[str, Any]]:
        return self.get_value('subsystems.cranes', [])

    @property
    def grippers(self) -> list[dict[str, Any]]:
        return self.get_value('subsystems.grippers', [])

    @property
    def power(self) -> dict[str, Any] | None:
        return self.get_value('power')

    @property
    def faults(self) -> dict[str, Any]:
        return self.require_value('faults')

    @property
    def attachments(self) -> list[dict[str, Any]]:
        """
        Reported dynamic mount states. Permanent equipment remains in the profile.
        """
        return self.get_value('attachments', [])

    ########################
    # Mutators specialized #
    ########################
    def set_attachments(self, attachments: list[Mapping[str, Any]], *,
                        context: StateContext | None = None) -> None:
        """
        Replace the complete dynamic-mount report transactionally (not physical actuation).
        """

        if not isinstance(attachments, list):
            raise TypeError('attachments must be a list of mount state records')

        self.update({'attachments': [dict(item) for item in attachments]}, context=context)

    def set_localization_unavailable(
        self,
        status: str,
        *,
        observed_at: str | None = None,
        context: StateContext | None = None,
    ) -> None:
        """
        Set localization to LOST/UNKNOWN and remove the previous pose.
        """

        if status not in (LocalizationStatus.LOST.value, LocalizationStatus.UNKNOWN.value):
            raise ValueError(
                "Only LOST or UNKNOWN are supported. "
                "Use set_value() for other statuses."
            )

        if self.mobile_base is None:
            raise ValueError("This document contains no mobile-base state")

        previous = self.get_value(
            "subsystems.mobile_base.localization"
        )
        had_pose = isinstance(previous, dict) and "pose" in previous

        localization = {"status": status}

        if observed_at is not None:
            localization["observed_at"] = observed_at

        # Replace the complete localization object.     #
        # Validation occurs before committing the edit. #
        self.update(
            {"subsystems.mobile_base.localization": localization},
            context=context,
        )

        # Warn only after successful validation and actual pose removal. #
        if had_pose:
            warnings.warn(
                "Previous localization pose removed from this "
                "contract instance because localization is unavailable.",
                UserWarning,
                stacklevel=2,
            )
