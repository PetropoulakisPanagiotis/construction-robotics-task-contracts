"""Pure geometry helpers for prospective navigation goal verification.

These functions compare validated geometry only. They do NOT establish TF
registration, evidence freshness, localization health or mission completion.
"""
from __future__ import annotations

import math
from typing import Mapping


def normalized_quaternion(q: Mapping[str, float], norm_tolerance: float = 1e-3) -> tuple[float, float, float, float]:
    """Reject non-unit/invalid quaternion rather than silently accepting it."""
    try:
        if any(isinstance(q[key], bool) or not isinstance(q[key], (int, float)) for key in ('x', 'y', 'z', 'w')):
            raise ValueError('quaternion components must be numeric')
        components = tuple(float(q[key]) for key in ('x', 'y', 'z', 'w'))
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise ValueError('quaternion requires finite x,y,z,w') from exc
    if not all(math.isfinite(value) for value in components):
        raise ValueError('nonfinite quaternion component')
    norm = math.hypot(*components)
    if not math.isfinite(norm) or abs(norm - 1.0) > norm_tolerance:
        raise ValueError('quaternion not sufficiently unit length')
    return tuple(value / norm for value in components)


def orientation_error_rad(expected: Mapping[str, float], observed: Mapping[str, float],
                          comparison: str = 'yaw') -> float:
    """Yaw angle error or sign-invariant SO(3) geodesic rotation angle in radians."""
    a, b = normalized_quaternion(expected), normalized_quaternion(observed)
    if comparison == 'quaternion_angular_distance':
        dot = abs(sum(x * y for x, y in zip(a, b)))
        return 2.0 * math.acos(min(1.0, max(-1.0, dot)))
    if comparison == 'yaw':
        def yaw(q):
            x, y, z, w = q
            return math.atan2(2*(w*z+x*y), 1-2*(y*y+z*z))
        difference = yaw(a) - yaw(b)
        return abs(math.atan2(math.sin(difference), math.cos(difference)))
    raise ValueError(f'unknown orientation comparison: {comparison}')


def position_error_m(expected: Mapping[str, float], observed: Mapping[str, float],
                     axes: str = 'xy') -> float:
    """Euclidean position difference; caller must first establish common frame."""
    if axes not in ('xy', 'xyz'):
        raise ValueError(f'unknown position axes: {axes}')
    try:
        if any(isinstance(point[axis], bool) or not isinstance(point[axis], (int, float))
               for point in (expected, observed) for axis in axes):
            raise ValueError('position components must be numeric')
        difference = [float(expected[axis]) - float(observed[axis]) for axis in axes]
    except (KeyError, ValueError, TypeError, OverflowError) as exc:
        raise ValueError('position requires finite numeric components') from exc
    if not all(math.isfinite(value) for value in difference):
        raise ValueError('nonfinite position component')
    result = math.hypot(*difference)
    if not math.isfinite(result):
        raise ValueError('position distance overflow')
    return result
