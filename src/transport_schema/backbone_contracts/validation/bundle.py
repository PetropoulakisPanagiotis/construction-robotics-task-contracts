"""Offline integrated contract-bundle consistency validation.

The data source is explicit. Neither this module nor the CLI discovers hardware,
selects an environment map or enables a task for execution.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from ..storage.json_codec import strict_json_loads
from ..types.enums import Severity
from ..resolution.providers.verification import TASK_CAPABILITY
from .result import ValidationReport
from .robot_profile_validator import RobotProfileValidator
from .operating_context_validator import RobotOperatingContextValidator
from .semantic_environment_validator import SemanticEnvironmentValidator
from .verification_rule_validator import VerificationRuleValidator


def _load(path: Path) -> dict[str, Any]:
    return strict_json_loads(path.read_text(encoding='utf-8'))


def validate_bundle(root: str | Path) -> ValidationReport:
    """Validate all shipped contract documents, identities and static references."""
    root = Path(root)
    result = ValidationReport()
    semantic = _load(root / 'semantic_zones/semantic_zones.json')
    resources = {}
    for path in sorted((root / 'environment_resources').glob('*.json')):
        obj = _load(path)
        resource_id = obj.get('environment_id')
        if not isinstance(resource_id, str) or not resource_id:
            result.add('structure', Severity.ERROR.value, 'ENVIRONMENT.IDENTITY',
                       f'Missing environment_id in {path.name}', blocking=True)
            continue
        if path.stem != resource_id or resource_id in resources:
            result.add('consistency', Severity.ERROR.value, 'ENVIRONMENT.FILENAME',
                       f'Duplicate or mismatched environment ID: {path.name}', blocking=True)
        resources[resource_id] = obj

    registrations = {}
    for path in sorted((root / 'spatial_registrations').glob('*.json')):
        obj = _load(path)
        registration_id = obj.get('registration_id')
        if not isinstance(registration_id, str) or not registration_id or path.stem != registration_id or registration_id in registrations:
            result.add('consistency', Severity.ERROR.value, 'REGISTRATION.FILENAME',
                       f'Duplicate or mismatched registration ID: {path.name}', blocking=True)
            continue
        registrations[registration_id] = obj

    env_report = SemanticEnvironmentValidator().check(semantic, resources, root=root,
                                                       registrations=registrations)
    result.extend(env_report)
    if not env_report.valid:
        return result

    rules = {}
    for file in sorted((root / 'verification_rules').glob('*.example.json')):
        rule = _load(file)
        key = rule.get('task_type')
        if key in rules:
            result.add('consistency', Severity.ERROR.value, 'VERIFICATION.DUPLICATE_TASK_TYPE',
                       f'Duplicate rule for task type: {key}', blocking=True)
        rules[key] = rule
        result.extend(VerificationRuleValidator().check(rule))

    for folder in sorted((root / 'robot_profiles').iterdir()):
        if not folder.is_dir():
            continue
        profile = _load(folder / 'robot_profile.json')
        capabilities = _load(folder / 'assets/capabilities/capabilities.json')
        context = _load(folder / 'robot_operating_context.json')
        result.extend(RobotProfileValidator().check(profile, capabilities=capabilities))
        result.extend(RobotOperatingContextValidator().check(context, profile=profile,
                                                              semantic_zones=semantic))
        if profile.get('robot_id') != folder.name:
            result.add('consistency', Severity.ERROR.value, 'PROFILE.DIRECTORY_ID',
                       f'{folder.name}: robot_id does not match directory', blocking=True)
        for kind, rule in rules.items():
            if TASK_CAPABILITY.get(kind) in capabilities.get('capability_profiles', {}):
                result.extend(VerificationRuleValidator().check(rule, capabilities=capabilities))

        result.add('admission', Severity.UNKNOWN.value, 'ROBOT.HARDWARE_UNVERIFIED',
                   f'{folder.name}: illustrative hardware/limits; physical inventory not attested')
    return result
