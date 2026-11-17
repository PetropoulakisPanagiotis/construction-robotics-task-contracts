"""
Robot-state resolution registration, not a second robot-state validator.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any, Mapping

from ...constants import PROFILE_REVISION_FIELD, ROBOT_ID_FIELD

from ...base import get_path
from ...errors import ConfigurationError
from ...base import ContractValidator
from ...types.enums import Severity, SourceMethod
from ..consistency_codes import ConsistencyCode
from ..source_types import SourceDiagnostic
from ...storage.profile_repository import ProfileRepository
from ...validation.robot_state_validator import RobotStateValidator, StateContext
from .base import ContextSession, ResolutionContract
from .manifest import load_packaged_manifest

_MANIFEST = load_packaged_manifest('robot_state', 'robot_state.schema.json')

# Missing fields #
_MISSING = object()


class RobotStateContextSession(ContextSession):
    """
    Resolve only an *exact* registered profile revision, never guess hardware state.
    """
    def __init__(self, context: StateContext | None, registry_root: Path | str | None):
        super().__init__(context)

        self.repository = ProfileRepository(registry_root) if registry_root is not None else None
        self.profile_bound: tuple[str, str] | None = None # Robot and profile revision

    def ensure(self, candidate: dict[str, Any]) -> None:

        # Can we load the profile #
        if self.repository is None or not self.report.valid:
            return

        # Parse #
        robot_id = get_path(candidate, ROBOT_ID_FIELD)
        revision = get_path(candidate, PROFILE_REVISION_FIELD)

        if not isinstance(robot_id, str) or not isinstance(revision, str):
            return

        # Already loaded #
        if self.profile_bound == (robot_id, revision):
            return

        try:
            matched = self.repository.revision(robot_id, revision)
            if (self.context is not None and self.context.profile is not None
                    and self.context.profile.data != matched.data):
                raise ConfigurationError('Explicit profile does not match registered exact revision')

            # Update context #
            self.context = replace(self.context or StateContext(), profile=matched)
            self.profile_bound = (robot_id, revision)

        # Look-up errors #
        except (OSError, ValueError) as exc:
            self.report.add('reference', Severity.UNKNOWN.value, 'PROFILE.CONTEXT_UNAVAILABLE',
                            f'Exact profile context {robot_id}/{revision} unavailable: {exc}',
                            PROFILE_REVISION_FIELD, blocking=True)


class RobotStateResolutionContract(ResolutionContract):
    def prepare_context(self, context: StateContext | None, validator: ContractValidator) -> StateContext | None:
        if context is not None:
            return context
        return validator.make_context() if isinstance(validator, RobotStateValidator) else None

    def source_target_issues(self, source_id: str, definition: Mapping[str, Any]) -> tuple[SourceDiagnostic, ...]:
        # Descriptive generators cannot manufacture observed robot state. #
        if (definition['method'] in {SourceMethod.CONSTANT.value, SourceMethod.TEMPLATE.value,
                                     SourceMethod.FILE_LOOKUP.value}
                and definition['target_path'] != 'status_message'):
            return (SourceDiagnostic(ConsistencyCode.SOURCE_DESCRIPTIVE_ONLY.value, source_id,
                                     'Text/file generators may only target optional descriptive status_message'),)
        return ()

    def context_session(self, context: StateContext | None, registry_root: Path | str | None) -> ContextSession:
        return RobotStateContextSession(context, registry_root)

    def skip_rule(self, path: str, candidate: dict[str, Any], context: StateContext | None) -> bool:
        """
        A missing optional container is not automatically an absent sensor report.
        """
        # If exist do not skip rule #
        if get_path(candidate, path, _MISSING) is not _MISSING:
            return False

        # Get profile #
        profile = context.profile.data if context is not None and context.profile is not None else None

        if path in ('subsystems.mobile_base', 'subsystems.manipulators', 'subsystems.grippers'):
            if profile is None:
                return True

            # If subsystem does not exist return true #
            subsystems = profile['subsystems']
            key = path.rsplit('.', 1)[-1]
            return not subsystems[key]

        # Missing attachments field — skip_rule() cases:                         #   
        # 1. No profile available        -> True  (skip: hardware unknown)       #
        # 2. dynamic_mounts = []         -> True  (skip: no mounts declared)     #
        # 3. One dynamic mount declared  -> False (evaluate missing-field rule)  #
        # 4. Three dynamic mounts        -> False (evaluate missing-field rule)  #
        #                                                                        #
        # This only decides whether to evaluate the attachments resolution rule. #
        # Individual mounts and attachments are checked by RobotStateValidator.  #
        if path == 'attachments':
            return profile is None or not profile['dynamic_mounts']

        return False

# Register #
ROBOT_STATE = RobotStateResolutionContract(
    document_type='robot_state',
    schema_name='robot_state.schema.json',
    rule_modules=_MANIFEST.rule_modules,
    validator_factory=RobotStateValidator,
    sources_schema_name='robot_state_sources.schema.json',
    defaults_schema_name='robot_state_defaults.schema.json',
    permits_sources=True,
    reviewed_inputs=_MANIFEST.reviewed_inputs,
)
