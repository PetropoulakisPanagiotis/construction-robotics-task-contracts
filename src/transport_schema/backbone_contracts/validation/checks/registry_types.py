"""Lightweight check results; pure check modules do not import validators."""
from __future__ import annotations

from dataclasses import dataclass

from ...types.enums import CheckStatus


@dataclass(frozen=True)
class CheckOutcome:
    """PASS, FAIL, or UNKNOWN; absence of evidence never becomes PASS."""
    status: CheckStatus | str
    message: str = ''

    def __post_init__(self) -> None:
        object.__setattr__(self, 'status', CheckStatus(self.status).value)
