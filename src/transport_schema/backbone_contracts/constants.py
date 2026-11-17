"""Fixed shared Python names; deployment settings remain in contract YAML."""
from typing import Final

from .types.enums import ResolutionMode


# Common identity fields; actual identifier values belong to documents. #
ROBOT_ID_FIELD: Final[str] = 'robot_id'
TASK_ID_FIELD: Final[str] = 'task_id'
EXECUTION_ID_FIELD: Final[str] = 'execution_id'
COMMAND_ID_FIELD: Final[str] = 'command_id'
PROFILE_REVISION_FIELD: Final[str] = 'profile_revision'

# Preserve the resolver's existing default; custom modes use the catalog. #
DEFAULT_RESOLUTION_MODE: Final[str] = ResolutionMode.ASSISTED.value
