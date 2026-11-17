"""
Final document decision for robot-state snapshots, separate from field actions.

A VALID_SNAPSHOT is a valid offline *document*, not evidence of current physical
robot state, an execution admission, or authorization to actuate anything.
A missing authoritative source is represented by a blocking finding before
this function is called.
"""
from __future__ import annotations

from ..types.enums import SnapshotOutcome


from .result import ValidationReport


def decide_snapshot(report: ValidationReport) -> str:
    """
    Map the complete validation report to its final document outcome.
    """
    if not isinstance(report, ValidationReport):
        raise TypeError('Expected ValidationReport')

    return SnapshotOutcome.VALID_SNAPSHOT.value if report.valid else SnapshotOutcome.REJECT_SNAPSHOT.value
