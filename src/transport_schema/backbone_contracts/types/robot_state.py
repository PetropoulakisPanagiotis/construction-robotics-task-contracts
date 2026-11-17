"""Robot-state vocabularies used by Python checks; JSON Schemas own the contract."""
from enum import Enum


class MotionState(str, Enum):
    STOPPED = 'STOPPED'
    MOVING = 'MOVING'
    UNKNOWN = 'UNKNOWN'


class LocalizationStatus(str, Enum):
    OK = 'OK'
    DEGRADED = 'DEGRADED'
    LOST = 'LOST'
    UNKNOWN = 'UNKNOWN'


class ObservationStatus(str, Enum):
    KNOWN = 'KNOWN'
    UNKNOWN = 'UNKNOWN'


class OperationalState(str, Enum):
    STANDBY = 'STANDBY'
    READY = 'READY'
    EXECUTING = 'EXECUTING'
    PAUSED = 'PAUSED'
    FAULT = 'FAULT'
    ESTOP = 'ESTOP'
    UNKNOWN = 'UNKNOWN'


class AttachmentStatus(str, Enum):
    ATTACHED = 'ATTACHED'
    EMPTY = 'EMPTY'
    UNKNOWN = 'UNKNOWN'


class PowerStatus(str, Enum):
    OK = 'OK'
    DEGRADED = 'DEGRADED'
    CRITICAL = 'CRITICAL'
    UNKNOWN = 'UNKNOWN'


# Physical fault severity differs from validation-report severity. #
class FaultSeverity(str, Enum):
    WARNING = 'WARNING'
    ERROR = 'ERROR'
    CRITICAL = 'CRITICAL'


class JointVelocityUnit(str, Enum):
    RAD_PER_S = 'RAD_PER_S'
    M_PER_S = 'M_PER_S'
