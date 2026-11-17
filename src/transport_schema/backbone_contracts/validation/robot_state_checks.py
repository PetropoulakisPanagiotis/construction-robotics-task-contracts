"""Robot-state mandatory mathematical bindings and their validation-stage schedule."""
from __future__ import annotations

from pathlib import Path
from types import MappingProxyType
from typing import Final

from ..types.enums import MathematicalCheck
from ..types.robot_state import LocalizationStatus, MotionState
from .config import load_robot_state_validation_document
from .checks.config import CheckBinding, check_bindings_from_document


# The validator runs these within its existing stages to preserve finding order. #
LOCALIZATION_QUATERNION_BINDING: Final[str] = 'localization_quaternion'
STOPPED_BASE_VELOCITY_BINDING: Final[str] = 'stopped_base_velocity'
SCHEDULED_BINDINGS = frozenset((LOCALIZATION_QUATERNION_BINDING, STOPPED_BASE_VELOCITY_BINDING))


# These bindings express required contract invariants, not deployment choices. #
# Reject configuration changes that could silently bypass existing checks.      #
REQUIRED_BINDINGS = MappingProxyType({
    LOCALIZATION_QUATERNION_BINDING: (
        MathematicalCheck.QUATERNION_UNIT_NORM.value,
        'subsystems.mobile_base.localization.pose.orientation',
        'subsystems.mobile_base.localization.status', frozenset((LocalizationStatus.OK.value, LocalizationStatus.DEGRADED.value)),
    ),
    STOPPED_BASE_VELOCITY_BINDING: (
        MathematicalCheck.STOPPED_VELOCITY_CONSISTENCY.value,
        'subsystems.mobile_base',
        'subsystems.mobile_base.motion_state', frozenset((MotionState.STOPPED.value,)),
    ),
})


def robot_state_check_bindings_from_document(data: dict) -> tuple[CheckBinding, ...]:
    """Verify this contract's mandatory bindings in an already validated document."""
    return check_bindings_from_document(data, required_bindings=REQUIRED_BINDINGS)


def load_robot_state_check_bindings(path: str | Path | None = None) -> tuple[CheckBinding, ...]:
    """Read mathematical bindings from one contract YAML (packaged or explicit)."""
    return robot_state_check_bindings_from_document(load_robot_state_validation_document(path))
