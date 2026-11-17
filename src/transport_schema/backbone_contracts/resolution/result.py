"""
Generic resolution candidate, field actions, decisions, and validation audit.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field, asdict
from typing import Any

from ..constants import DEFAULT_RESOLUTION_MODE
from ..types.enums import ResolutionMode

from ..validation.result import ValidationReport
from ..validation.snapshot_decision import decide_snapshot

# What attempt and what happened #
@dataclass(frozen=True)
class ResolutionActionRecord:
    path: str # Which field
    action: str
    outcome: str
    source: str
    note: str
    policy_mode: str   # STRICT / per field 
    policy_origin: str # override or default

# Which Policy but resolution might failed -> see ResolutionActionRecord #
# one policy decision can correspond to multiple attempted actions.     #
@dataclass(frozen=True)
class PolicyDecision:
    path: str
    mode: str
    origin: str # override or default selection
    rule_present: bool

# Output of ResolutionEngine.resolve()
@dataclass
class ResolutionResult:
    candidate: dict[str,Any] # JSON instance
    actions: list[ResolutionActionRecord] = field(default_factory=list)
    report: ValidationReport = field(default_factory=ValidationReport)
    policy_decisions: list[PolicyDecision] = field(default_factory=list)
    default_mode: str = DEFAULT_RESOLUTION_MODE # For all fields

    def __post_init__(self) -> None:
        if isinstance(self.default_mode, ResolutionMode):
            self.default_mode = self.default_mode.value

    @property
    def snapshot_outcome(self) -> str:
        """
        Offline final validation outcome; never a robot motion/stop command.
        """
        return decide_snapshot(self.report)

    def to_dict(self) -> dict:
        return {'candidate': deepcopy(self.candidate),
                'snapshot_outcome': self.snapshot_outcome,
                'actions': [asdict(x) for x in self.actions],
                'policy_selection': {'default':self.default_mode,
                                    'decisions':[asdict(x) for x in self.policy_decisions]},
                'validation': self.report.to_dict()}
