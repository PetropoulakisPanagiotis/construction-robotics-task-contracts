"""Conservative admission boundary for independently checked runtime prerequisites.

No runtime checker is installed: an offline contract bundle alone cannot
authorize motion, map switching, transport, loading or unloading.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

from ..resolution.providers.environment import resolve_zone_resources
from ..resolution.providers.verification import TASK_CAPABILITY
from ..validation.operating_context_validator import RobotOperatingContextValidator
from ..validation.robot_profile_validator import RobotProfileValidator
from ..validation.verification_rule_validator import VerificationRuleValidator
from ..validation.semantic_environment_validator import SemanticEnvironmentValidator


@dataclass(frozen=True)
class AdmissionDecision:
    result: str
    blockers: tuple[str, ...]
    candidates: Mapping[str, Any] | None


def assess_task(task: Mapping[str, Any], *, profile: Mapping[str, Any],
                capabilities: Mapping[str, Any], operating_context: Mapping[str, Any],
                semantic_zones: Mapping[str, Any], resources: Mapping[str, Mapping[str, Any]],
                rule: Mapping[str, Any]) -> AdmissionDecision:
    """Return REJECTED or REVIEW_REQUIRED; no invented admission evidence.

    Actual authority must be attached to a separately deployed runtime
    admission checker with fresh TF, map registration, limits and permissions.
    """
    required = ('task_id', 'task_revision', 'task_type', 'robot_id', 'zone_ref',
                'verification_rule_id')
    missing = [name for name in required if not isinstance(task.get(name), str)
               or not task[name].strip()]
    if missing:
        return AdmissionDecision('REJECTED', (f'Missing task identity/reference: {missing}',), None)
    checks = [
        RobotProfileValidator().check(profile, capabilities=capabilities),
        RobotOperatingContextValidator().check(operating_context,
                                              profile=profile, semantic_zones=semantic_zones),
        SemanticEnvironmentValidator().check(semantic_zones, resources),
        VerificationRuleValidator().check(rule, capabilities=capabilities),
    ]
    blockers = [f'{finding.code}: {finding.message}' for report in checks
                for finding in report.findings if finding.blocking]
    if (profile.get('robot_id') != task['robot_id'] or
        capabilities.get('robot_id') != task['robot_id'] or
        operating_context.get('robot_id') != task['robot_id']):
        blockers.append('Task robot_id does not match profile/capability/context identity')
    if task['task_type'] not in TASK_CAPABILITY or rule.get('task_type') != task['task_type']:
        blockers.append('Task family/verification rule mismatch')
    if rule.get('verification_rule_id') != task['verification_rule_id']:
        blockers.append('Verification rule identity mismatch')
    zone = semantic_zones.get('zones', {}).get(task['zone_ref'])
    if not zone:
        blockers.append('Unknown zone_ref')
    elif task['zone_ref'] not in operating_context.get('authorized_zone_refs', []):
        blockers.append('Zone is not declared authorized in selected operating-context revision')
    candidates = None
    if not blockers:
        candidates = resolve_zone_resources(task['zone_ref'], dict(semantic_zones),
                                            {k: dict(v) for k, v in resources.items()})
    if blockers:
        return AdmissionDecision('REJECTED', tuple(blockers), candidates)
    return AdmissionDecision('REVIEW_REQUIRED',
                             ('Runtime admission missing: verify current state, actual map asset and frame registration, '
                              'operation/transit permissions, installed hardware, payload/retention, local safety and TF freshness',),
                             candidates)
