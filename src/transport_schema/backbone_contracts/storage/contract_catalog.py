"""Typed offline registries backed by the existing immutable ContractRepository.

All records are declarations. Historical revisions are never auto-activated.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from ..models.capabilities import RobotCapabilities
from ..models.environment_resource import EnvironmentResource
from ..models.spatial_registration import SpatialRegistration
from ..models.operating_context import RobotOperatingContext
from ..models.robot_profile import RobotProfile
from ..models.semantic_zones import SemanticZones
from ..models.verification_rule import VerificationRule
from ..models.task import Task
from ..models.composite_execution import CompositeExecution
from ..models.command import TaskCommand
from ..models.feedback import TaskFeedback
from ..models.issue_policies import IssuePolicies
from ..models.verification_policy import VerificationPolicy
from ..models.evidence_record import EvidenceRecord
from ..errors import ContractValidationError
from .contract_repository import ContractRepository


# Family -> schema-backed model, identity field, revision field, fixed partition. #
# semantic_zones has a singleton dataset rather than a declared semantic ID.    #
# verification_rule has no revision: registry keys use a content SHA-256 digest. #
CONTRACT_TYPES = {
    'robot_profile': (RobotProfile, 'robot_id', 'profile_revision', None),
    'capabilities': (RobotCapabilities, 'robot_id', 'capability_revision', None),
    'operating_context': (RobotOperatingContext, 'robot_id', 'revision', None),
    'semantic_zones': (SemanticZones, None, 'revision', 'semantic_zones'),
    'environment_resource': (EnvironmentResource, 'environment_id', 'revision', None),
    'spatial_registration': (SpatialRegistration, 'registration_id', 'revision', None),
    'verification_rule': (VerificationRule, 'verification_rule_id', None, None),
    'task': (Task, 'task_id', 'task_revision', None),
    'composite_execution': (CompositeExecution, 'execution_id', None, None),
    'command': (TaskCommand, 'command_id', None, None),
    'feedback': (TaskFeedback, 'event_id', None, None),
    'issue_policies': (IssuePolicies, 'policy_set_id', None, None),
    'verification_policy': (VerificationPolicy, 'policy_id', 'policy_revision', None),
    'evidence_record': (EvidenceRecord, 'event_id', None, None),
}


class ContractCatalog:
    """Explicit contract-family registry; no new persistence or activation layer."""

    def __init__(self, root: str | Path):
        self.root = Path(root)

    def repository(self, contract_type: str) -> ContractRepository:
        model, identity_field, revision_field, fixed_identity = CONTRACT_TYPES[contract_type]
        return ContractRepository(self.root, contract_type, model.schema_name,
                                  identity_field=identity_field,
                                  revision_field=revision_field,
                                  fixed_identity=fixed_identity)

    def register(self, contract_type: str, document: Mapping[str, Any]) -> dict[str, str]:
        repository = self.repository(contract_type)
        model = CONTRACT_TYPES[contract_type][0](document)
        if hasattr(model, 'check_local'):
            report = model.check_local()
            if not report.valid:
                raise ContractValidationError(report)
        identity, revision = repository.document_key(document)
        # Event and command IDs identify one immutable record, not a series of
        # content-hash revisions. Conflicting data must use a new identity.
        if contract_type in ('command', 'feedback', 'evidence_record', 'composite_execution'):
            if repository.list_revisions(identity):
                raise FileExistsError(f'Immutable {contract_type} identity already registered: {identity}')
        path = repository.register_revision(document)
        return {'contract_type': contract_type, 'identity': identity,
                'revision': revision, 'path': str(path),
                'status': 'REGISTERED_OFFLINE_ONLY'}

    def revision(self, contract_type: str, identity: str, revision: str) -> dict[str, Any]:
        return self.repository(contract_type).revision(identity, revision)

    def list_revisions(self, contract_type: str, identity: str) -> list[str]:
        return self.repository(contract_type).list_revisions(identity)

    def list_identities(self, contract_type: str) -> list[str]:
        """List offline registered IDs, never active robot assignments."""
        self.repository(contract_type)  # Validate the registered family. #
        folder = (self.root / contract_type)
        if not folder.is_dir() or folder.is_symlink():
            return []
        return sorted(path.name for path in folder.iterdir()
                      if path.is_dir() and not path.is_symlink())

    def execution_history(self, task_id: str, task_revision: int, execution_id: str,
                          robot_id: str) -> dict[str, list[dict[str, Any]]]:
        """Read immutable events for exactly one task revision and robot execution.

        Registry contents are schema-validated records, not authenticated evidence.
        The caller must independently establish source trust before verification.
        """
        if (not task_id or not isinstance(task_revision, int) or
                isinstance(task_revision, bool) or task_revision < 1 or
                not execution_id or not robot_id):
            raise ValueError('Exact task revision, execution ID and robot ID required')
        result = {'feedback': [], 'evidence_records': []}
        for family, key in (('feedback', 'feedback'), ('evidence_record', 'evidence_records')):
            for identity in self.list_identities(family):
                revisions = self.list_revisions(family, identity)
                if len(revisions) != 1:
                    raise ValueError('Ambiguous immutable event identity: ' + identity)
                record = self.revision(family, identity, revisions[0])
                if any(record.get(field) != value for field, value in (
                        ('task_id', task_id), ('task_revision', task_revision),
                        ('execution_id', execution_id))):
                    continue
                if record.get('robot_id') != robot_id:
                    raise ValueError('Event robot mismatch for selected execution: ' + identity)
                result[key].append(record)
            result[key].sort(key=lambda event: (event['event_at'], event['event_id']))
        return result
