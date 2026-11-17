"""Pure mathematical checks for orientation and rotation representations.

These functions validate algebraic invariants only. A unit quaternion or a valid
SO(3) matrix is NOT proof that a pose is current, registered, or physically correct.
They do not normalize, repair, or infer missing measurements.
"""
from __future__ import annotations

from math import isfinite, sqrt
from typing import Any, Mapping

from ...types.enums import CheckStatus

from .registry_types import CheckOutcome
from ._numeric import finite_numbers


def check_quaternion_unit_norm(value: Any, *, tolerance: float) -> CheckOutcome:
    """Verify ||(x, y, z, w)|| = 1 within an absolute norm tolerance."""
    if not isinstance(value, Mapping) or any(k not in value for k in ('x', 'y', 'z', 'w')):
        return CheckOutcome(CheckStatus.FAIL.value, 'Orientation quaternion must contain x, y, z, w')

    components = finite_numbers(value[k] for k in ('x', 'y', 'z', 'w'))
    if components is None:
        return CheckOutcome(CheckStatus.FAIL.value, 'Orientation quaternion components must be finite numbers')

    norm = sqrt(sum(x * x for x in components))
    if not isfinite(norm) or abs(norm - 1.0) > tolerance:
        return CheckOutcome(CheckStatus.FAIL.value,
                            f'Orientation quaternion must have unit norm (tolerance {tolerance:g}), '
                            f'got {norm:.6g}')

    return CheckOutcome(CheckStatus.PASS.value)


def check_rotation_matrix_so3(value: Any, *, tolerance: float) -> CheckOutcome:
    """Verify a real 3x3 matrix belongs to SO(3) within numeric tolerance.

    Both ||R^T R - I||_F and |det(R) - 1| must be <= tolerance.
    This check is available in the catalog but is not bound to robot_state yet.
    """
    if not isinstance(value, (list, tuple)) or len(value) != 3 or any(
        not isinstance(row, (list, tuple)) or len(row) != 3 for row in value
    ):
        return CheckOutcome(CheckStatus.FAIL.value, 'Rotation matrix must be a 3x3 numeric array')

    entries = finite_numbers(v for row in value for v in row)
    if entries is None:
        return CheckOutcome(CheckStatus.FAIL.value, 'Rotation matrix entries must be finite numbers')
    value = (entries[:3], entries[3:6], entries[6:])

    # Frobenius norm of R^T R - I; columns must be mutually orthonormal. #
    try:
        residual_sq = sum(
            (sum(value[k][i] * value[k][j] for k in range(3)) - (1.0 if i == j else 0.0)) ** 2
            for i in range(3) for j in range(3)
        )
    except OverflowError:
        return CheckOutcome(CheckStatus.FAIL.value, 'Rotation matrix arithmetic exceeds the finite numeric range')
    orthogonality_error = sqrt(residual_sq)

    # det(R) must be +1; reflections are excluded even when orthogonal. #
    a, b, c = value[0]
    d, e, f = value[1]
    g, h, i = value[2]
    determinant = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)

    if (not isfinite(orthogonality_error) or not isfinite(determinant)
            or orthogonality_error > tolerance or abs(determinant - 1.0) > tolerance):
        return CheckOutcome(CheckStatus.FAIL.value,
                            f'Rotation matrix is not in SO(3) (orthogonality error '
                            f'{orthogonality_error:.6g}, determinant {determinant:.6g})')

    return CheckOutcome(CheckStatus.PASS.value)
