"""Distinct identifier hints; schemas and registries still validate actual values."""
from typing import NewType


# Static identity types; these do not allocate IDs or enforce their format. #
RobotId = NewType('RobotId', str)
TaskId = NewType('TaskId', str)
ExecutionId = NewType('ExecutionId', str)
CommandId = NewType('CommandId', str)
ZoneId = NewType('ZoneId', str)
EnvironmentId = NewType('EnvironmentId', str)
VerificationRuleId = NewType('VerificationRuleId', str)
ProfileRevision = NewType('ProfileRevision', str)
CapabilityRevision = NewType('CapabilityRevision', str)
OperatingContextRevision = NewType('OperatingContextRevision', str)
SemanticRevision = NewType('SemanticRevision', int)
EnvironmentRevision = NewType('EnvironmentRevision', int)
