"""Domain-wide structural, local, and explicitly supplied reference validation."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from ..models.schema_contract import SchemaBindingValidator
from ..schema_registry import SchemaRegistry
from .schema_validator import SchemaValidator
from ..storage.contract_catalog import CONTRACT_TYPES
from .result import ValidationReport
from .domain_settings import load_domain_validation_settings, DomainValidationSettings


class RelatedDocumentValidator:
    """Combine structural and explicitly requested consistency validation.

    The stages are not interchangeable: missing companions mean STRUCTURE_ONLY,
    never a presumption that references, maps, or hardware were verified.
    """

    def __init__(self, contract_type: str, *, profile: dict | None = None,
                 capabilities: dict | None = None, zones: dict | None = None,
                 resources: dict | None = None, resource_root: Path | None = None,
                 registrations: dict | None = None,
                 settings: DomainValidationSettings | None = None,
                 schemas: SchemaRegistry | None = None):
        self.contract_type = contract_type
        self.model_cls = CONTRACT_TYPES[contract_type][0]
        self.schema = SchemaBindingValidator(self.model_cls.schema_name,
                                             schemas=SchemaValidator(schemas))
        self.children = None
        self.profile = profile
        self.capabilities = capabilities
        self.zones = zones
        self.resources = resources
        self.registrations = registrations
        self.resource_root = resource_root
        self.settings = settings or load_domain_validation_settings(contract_type)
        self.settings.check_companions(profile=profile, capabilities=capabilities,
                                       zones=zones, resources=resources)

    @property
    def has_related(self) -> bool:
        return any(value is not None for value in (self.profile, self.capabilities,
                                                    self.zones, self.resources, self.registrations, self.children))

    @property
    def validation_scope(self) -> str:
        if self.has_related:
            return 'STRUCTURE_AND_CONSISTENCY'
        if hasattr(self.model_cls, 'check_local'):
            return 'STRUCTURE_AND_LOCAL_CHECKS'
        return 'STRUCTURE_ONLY'

    def check(self, document: Mapping[str, Any], *, context: Any = None) -> ValidationReport:
        report = self.schema.check(document)
        if not report.valid:
            return report
        # Companion files are inputs too; do not assume their structural validity. #
        related = ((self.profile, 'robot_profile.schema.json'),
                   (self.capabilities, 'capabilities.schema.json'),
                   (self.zones, 'semantic_zones.schema.json'))
        for value, schema in related:
            if value is not None:
                report.extend(SchemaBindingValidator(schema, self.schema.schemas).check(value))
        if self.resources is not None:
            for value in self.resources.values():
                report.extend(SchemaBindingValidator('environment_resource.schema.json', self.schema.schemas).check(value))
        if not report.valid:
            return report
        model = self.model_cls(document, validate=False)
        if hasattr(model, 'check_local'):
            report.extend(model.check_local())
            if not report.valid:
                return report
        if self.contract_type == 'robot_profile' and self.capabilities is not None:
            report.extend(model.check_consistency(self.capabilities))
        elif self.contract_type == 'capabilities' and self.profile is not None:
            report.extend(model.check_consistency(self.profile))
        elif self.contract_type == 'operating_context' and (self.profile is not None or self.zones is not None):
            report.extend(model.check_consistency(profile=self.profile, semantic_zones=self.zones))
        elif self.contract_type == 'semantic_zones' and self.resources is not None:
            report.extend(model.check_consistency(self.resources, root=self.resource_root,
                                                  registrations=self.registrations))
        elif self.contract_type == 'environment_resource' and self.zones is not None:
            from ..models.semantic_zones import SemanticZones
            resources = dict(self.resources or {})
            resources[model.environment_id] = model.to_dict()
            report.extend(SemanticZones(self.zones).check_consistency(resources,
                                                                     root=self.resource_root, registrations=self.registrations))
        elif self.contract_type == 'spatial_registration':
            from .spatial_registration_validator import SpatialRegistrationValidator
            report.extend(SpatialRegistrationValidator(self.schema.schemas).check(
                document, resources=self.resources,
                bim_context=self.zones.get('bim_context') if self.zones else None))
        elif self.contract_type == 'task':
            from .task_contract_validator import TaskContractValidator
            report.extend(TaskContractValidator(schemas=self.schema.schemas).check(
                document, profile=self.profile, capabilities=self.capabilities,
                zones=self.zones, resources=self.resources, registrations=self.registrations,
                children=self.children))
        elif self.contract_type == 'verification_rule':
            from .verification_rule_validator import VerificationRuleValidator
            report.extend(VerificationRuleValidator().check(document, capabilities=self.capabilities))
        return report


