"""Offline Information Backbone contracts and validated domain utilities."""
from .models.robot_state import RobotState
from .schema_registry import SchemaRegistry
from .validation.schema_validator import SchemaValidator
from .validation.robot_state_validator import RobotStateValidator, StateContext, RobotStateProfileContext
from .validation.result import Finding, ValidationReport
from .validation.snapshot_decision import decide_snapshot, SnapshotOutcome
from .storage.json_store import JsonStore
from .state.service import RobotStateService
from .errors import (ContractError, ContractValidationError, DocumentParseError,
                     SnapshotConflictError, ConfigurationError)

__all__ = ["RobotState", "SchemaRegistry", "SchemaValidator", "RobotStateValidator",
           "StateContext", "RobotStateProfileContext", "Finding", "ValidationReport", "decide_snapshot", "SnapshotOutcome", "JsonStore",
           "RobotStateService", "ContractError", "ContractValidationError",
           "DocumentParseError", "SnapshotConflictError", "ConfigurationError"]

from .storage.registry_paths import RegistryPaths
from .storage.profile_repository import ProfileRepository
from .storage.identity_registry import IdentifierAllocator
from .creation import IdentityService
__all__ += ["RegistryPaths", "ProfileRepository", "IdentifierAllocator", "IdentityService"]

from .resolution import (ResolutionEngine, PolicySelection, PolicyDecision,
                         load_policy_selection, validate_policy_selection)
__all__ += ["ResolutionEngine", "PolicySelection", "PolicyDecision",
            "load_policy_selection", "validate_policy_selection"]

# Full offline contracts: explicit structure, separate cross-file and admission checks. #
from .models.robot_profile import RobotProfile
from .models.capabilities import RobotCapabilities
from .models.operating_context import RobotOperatingContext
from .models.semantic_zones import SemanticZones
from .models.environment_resource import EnvironmentResource
from .models.spatial_registration import SpatialRegistration
from .validation.spatial_registration_validator import SpatialRegistrationValidator
from .models.verification_rule import VerificationRule
from .storage.contract_repository import ContractRepository
from .verification.evidence import verify_phase, PhaseVerification, CheckResult
from .admission.task_admission import assess_task, AdmissionDecision
__all__ += [
    'RobotProfile', 'RobotCapabilities', 'RobotOperatingContext', 'SemanticZones',
    'EnvironmentResource', 'SpatialRegistration', 'SpatialRegistrationValidator', 'VerificationRule', 'ContractRepository', 'verify_phase',
    'PhaseVerification', 'CheckResult', 'assess_task', 'AdmissionDecision',
]

from .storage.contract_catalog import ContractCatalog
__all__ += ["ContractCatalog"]

from .models.json_draft import JsonDraft
__all__ += ['JsonDraft']

from .validation.document_validator import RelatedDocumentValidator
from .validation.domain_settings import DomainValidationSettings, load_domain_validation_settings
__all__ += ["RelatedDocumentValidator", "DomainValidationSettings", "load_domain_validation_settings"]

# Task contracts share one model; composite execution is a separate binding record. #
from .models.task import Task
from .models.composite_execution import CompositeExecution
from .validation.task_contract_validator import TaskContractValidator
from .validation.composite_task_validator import CompositeTaskValidator, CompositeExecutionValidator
from .validation.task_command_validator import TaskCommandValidator
from .verification.task_outcome import TaskOutcomeEvaluator
from .verification.composite_task_outcome import CompositeTaskOutcomeEvaluator
__all__ += [
    'Task', 'CompositeExecution', 'TaskContractValidator',
    'CompositeTaskValidator', 'CompositeExecutionValidator',
    'TaskCommandValidator', 'TaskOutcomeEvaluator', 'CompositeTaskOutcomeEvaluator',
]
