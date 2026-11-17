"""Reported motion consistency checks; not local actuator or safety limits."""
from __future__ import annotations

from typing import Any, Mapping

from ...types.enums import CheckStatus
from ...types.robot_state import MotionState, ObservationStatus

from .registry_types import CheckOutcome
from ._numeric import finite_numbers


def check_stopped_velocity_consistency(value: Any, *, linear_tolerance_mps: float,
                                       angular_tolerance_radps: float) -> CheckOutcome:
    """Compare STOPPED state against available, measured planar velocity.

    UNKNOWN velocity does not establish a stationary robot. Tolerances are the
    existing StateContext values, NOT duplicated in mathematical-check YAML.
    """
    if not isinstance(value, Mapping):
        return CheckOutcome(CheckStatus.FAIL.value, 'Mobile-base state must be an object')

    # The YAML condition selects STOPPED; guard direct function calls too. #
    if value.get('motion_state') != MotionState.STOPPED.value:
        return CheckOutcome(CheckStatus.PASS.value)

    velocity = value.get('velocity')
    if velocity is None or (isinstance(velocity, Mapping) and velocity.get('status') == ObservationStatus.UNKNOWN.value):
        return CheckOutcome(CheckStatus.UNKNOWN.value,
                            'STOPPED is unverified without measured velocity '
                            '(or an independent stationary check)')

    if not isinstance(velocity, Mapping) or velocity.get('status') != ObservationStatus.KNOWN.value:
        return CheckOutcome(CheckStatus.FAIL.value, 'Reported velocity status is invalid')

    measured = finite_numbers((velocity.get('linear_x_mps'), velocity.get('angular_z_radps')))
    if measured is None:
        return CheckOutcome(CheckStatus.FAIL.value, 'KNOWN velocity must contain finite linear and angular values')

    linear, angular = measured
    if abs(linear) > linear_tolerance_mps or abs(angular) > angular_tolerance_radps:
        return CheckOutcome(CheckStatus.FAIL.value, 'Base STOPPED contradicts reported velocity')

    return CheckOutcome(CheckStatus.PASS.value)
