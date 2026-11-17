"""Static topology/geometry/resource consistency; no asset or TF registration."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from ..types.enums import Severity
from .environment_checks import cross_check_environment_resources
from .result import ValidationReport
from .schema_validator import SchemaValidator
from .spatial_registration_validator import SpatialRegistrationValidator


class SemanticEnvironmentValidator:
    def __init__(self, schema_validator: SchemaValidator | None = None):
        self.schema_validator = schema_validator or SchemaValidator()

    def check(self, semantic_zones: Mapping[str, Any], resources: Mapping[str, Mapping[str, Any]], *,
              root: Path | None = None,
              registrations: Mapping[str, Mapping[str, Any]] | None = None) -> ValidationReport:
        report = self.schema_validator.check(semantic_zones, 'semantic_zones.schema.json')
        if not resources:
            report.add('structure', Severity.ERROR.value, 'ENVIRONMENT.EMPTY',
                       'At least one environment resource is required', blocking=True)
        for environment_id, document in resources.items():
            for finding in self.schema_validator.check(document, 'environment_resource.schema.json').findings:
                report.add(finding.stage, finding.severity, finding.code,
                           f'{environment_id}: {finding.message}', finding.path, finding.blocking)
        if not report.valid:
            return report
        errors, warnings = cross_check_environment_resources(dict(semantic_zones),
                                                             {k: dict(v) for k, v in resources.items()}, root)
        for message in errors:
            report.add('consistency', Severity.ERROR.value, 'ENVIRONMENT.REFERENCE',
                       message, blocking=True)
        for message in warnings:
            report.add('consistency', Severity.UNKNOWN.value, 'ENVIRONMENT.UNVERIFIED', message)
        if registrations is not None:
            seen_pairs = set()
            for key, registration in registrations.items():
                if key != registration.get('registration_id'):
                    report.add('reference', Severity.ERROR.value, 'REGISTRATION.IDENTITY',
                               f'Registration key {key} does not match document identity', blocking=True)
                report.extend(SpatialRegistrationValidator(self.schema_validator).check(
                    registration, resources=resources, bim_context=semantic_zones.get('bim_context')))
                if all(name in registration for name in ('source', 'target')):
                    import json
                    pair = (json.dumps(registration['source'], sort_keys=True),
                            json.dumps(registration['target'], sort_keys=True))
                    if pair in seen_pairs:
                        report.add('consistency', Severity.ERROR.value, 'REGISTRATION.AMBIGUOUS',
                                   'Multiple registrations claim the same directed resource-bound frame pair',
                                   blocking=True)
                    seen_pairs.add(pair)
        return report
