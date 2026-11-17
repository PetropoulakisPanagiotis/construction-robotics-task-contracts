"""Shared, explicit Python vocabularies; serialized values remain plain strings.

Built-in names do not authorize execution. Registries select implementations;
the policy catalog may register additional resolution modes independently.
"""
from enum import Enum


# Built-in policies; YAML selects permissions and field-specific policies. #
class ResolutionMode(str, Enum):
    STRICT = 'STRICT'
    ASSISTED = 'ASSISTED'
    FLEXIBLE = 'FLEXIBLE'


# Validation findings, document decisions, and check results are distinct. #
class Severity(str, Enum):
    INFO = 'INFO'
    WARNING = 'WARNING'
    UNKNOWN = 'UNKNOWN'
    ERROR = 'ERROR'


class ValidationDecision(str, Enum):
    VALID = 'VALID'
    REVIEW_REQUIRED = 'REVIEW_REQUIRED'
    REJECTED = 'REJECTED'


class RequirementHandling(str, Enum):
    BLOCKING = 'blocking'
    REVIEW_REQUIRED = 'review_required'
    ADVISORY = 'advisory'


class VerificationGateDecision(str, Enum):
    READY = 'READY'
    READY_WITH_WARNINGS = 'READY_WITH_WARNINGS'
    REVIEW_REQUIRED = 'REVIEW_REQUIRED'
    BLOCKED = 'BLOCKED'


class SnapshotOutcome(str, Enum):
    VALID_SNAPSHOT = 'VALID_SNAPSHOT'
    REJECT_SNAPSHOT = 'REJECT_SNAPSHOT'


class CheckStatus(str, Enum):
    PASS = 'PASS'
    FAIL = 'FAIL'
    UNKNOWN = 'UNKNOWN'


# These are the entity kinds supported by create-only ID allocation. #
class EntityKind(str, Enum):
    TASK = 'task'
    COMMAND = 'command'
    EXECUTION = 'execution'


class ResolutionAction(str, Enum):
    MARK_UNKNOWN = 'MARK_UNKNOWN'
    REMOVE_FIELD = 'REMOVE_FIELD'
    REQUEST_SOURCE = 'REQUEST_SOURCE'


class SourceMethod(str, Enum):
    REGISTRY_LOOKUP = 'REGISTRY_LOOKUP'
    FILE_LOOKUP = 'FILE_LOOKUP'
    CONSTANT = 'CONSTANT'
    ENUM_DEFAULT = 'ENUM_DEFAULT'
    TEMPLATE = 'TEMPLATE'


class ResolutionActionOutcome(str, Enum):
    APPLIED = 'APPLIED'
    NOT_PERMITTED = 'NOT_PERMITTED'
    SOURCE_UNAVAILABLE = 'SOURCE_UNAVAILABLE'
    REQUIRED_SOURCE = 'REQUIRED_SOURCE'


class PolicyOrigin(str, Enum):
    GLOBAL_DEFAULT = 'GLOBAL_DEFAULT'
    PROPERTY_OVERRIDE = 'PROPERTY_OVERRIDE'


class MathematicalCheck(str, Enum):
    QUATERNION_UNIT_NORM = 'QUATERNION_UNIT_NORM'
    ROTATION_MATRIX_SO3 = 'ROTATION_MATRIX_SO3'
    STOPPED_VELOCITY_CONSISTENCY = 'STOPPED_VELOCITY_CONSISTENCY'


# Contract vocabularies constrained by the imported JSON Schemas. #
class TaskFamily(str, Enum):
    COMPOSITE = 'composite'
    NAVIGATION = 'navigation'
    TRANSPORT = 'transport'
    INSPECTION = 'inspection'
    MANIPULATION = 'manipulation'
    GRASPING = 'grasping'


class ZoneOperation(str, Enum):
    LOADING = 'loading'
    UNLOADING = 'unloading'
    INSPECTION = 'inspection'
    TRANSIT = 'transit'


class TopologyClass(str, Enum):
    SITE = 'bot:Site'
    BUILDING = 'bot:Building'
    STOREY = 'bot:Storey'
    SPACE = 'bot:Space'
    ZONE = 'bot:Zone'


class EnvironmentSetting(str, Enum):
    INDOOR = 'indoor'
    OUTDOOR = 'outdoor'
    MIXED = 'mixed'


class TerrainType(str, Enum):
    FLAT_FLOOR = 'flat_floor'
    UNEVEN_TERRAIN = 'uneven_terrain'
    SLOPED_FLOOR = 'sloped_floor'
    STAIRS = 'stairs'
