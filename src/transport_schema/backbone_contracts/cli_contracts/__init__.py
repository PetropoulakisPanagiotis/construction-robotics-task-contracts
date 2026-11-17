"""Explicit CLI adapters for implemented Backbone contract families."""
from __future__ import annotations

from .base import CliResult
from .robot_state import RobotStateCliHandler
from .robot_profile import RobotProfileCliHandler
from .capabilities import CapabilitiesCliHandler
from .operating_context import OperatingContextCliHandler
from .semantic_zones import SemanticZonesCliHandler
from .environment_resource import EnvironmentResourceCliHandler
from .spatial_registration import SpatialRegistrationCliHandler
from .verification_rule import VerificationRuleCliHandler
from .task import TaskCliHandler
from .composite_execution import CompositeExecutionCliHandler
from .command import CommandCliHandler
from .feedback import FeedbackCliHandler
from .issue_policies import IssuePoliciesCliHandler
from .verification_policy import VerificationPolicyCliHandler
from .evidence_record import EvidenceRecordCliHandler

# Each contract has exactly one handler. Shared document behavior is inherited. #
CONTRACT_HANDLERS = {
    handler.contract_type: handler
    for handler in (
        RobotStateCliHandler(),
        RobotProfileCliHandler(),
        CapabilitiesCliHandler(),
        OperatingContextCliHandler(),
        SemanticZonesCliHandler(),
        EnvironmentResourceCliHandler(),
        SpatialRegistrationCliHandler(),
        VerificationRuleCliHandler(),
        TaskCliHandler(),
        CompositeExecutionCliHandler(),
        CommandCliHandler(),
        FeedbackCliHandler(),
        IssuePoliciesCliHandler(),
        VerificationPolicyCliHandler(),
        EvidenceRecordCliHandler(),

    )
}

__all__ = ['CliResult', 'CONTRACT_HANDLERS']
