"""Static rule -> declared-evidence-provider resolution.

Scope: offline check coverage only. No ROS interfaces are called; candidate providers
are never treated as healthy, admissible or proof of PASS. Rules are evaluated later
against execution-linked physical evidence by a separate runtime component.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Any

TASK_CAPABILITY = {
    'navigation': 'navigation',
    'transport': 'material_transport',
    'inspection': 'inspection',
    'manipulation': 'manipulation',
    'grasping': 'grasping',
    'lifting': 'lifting',
}


@dataclass(frozen=True)
class CandidateProvider:
    owner_capability: str
    provider_id: str
    method: str
    dependency_path: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            'owner_capability': self.owner_capability,
            'provider_id': self.provider_id,
            'method': self.method,
            'dependency_path': list(self.dependency_path),
        }


def capability_paths(capabilities: dict[str, dict], start: str) -> dict[str, tuple[str, ...]]:
    """Find relevant suppliers through required capabilities and declared producers.

    A `provided_by` relationship is a provider dependency (e.g. localization
    provided by SLAM). It does not make SLAM a requirement of all navigation.
    Unknown dependencies are skipped here and rejected by the cross-file checker.
    """
    if start not in capabilities:
        return {}
    paths = {start: (start,)}
    queue = deque([start])
    while queue:
        name = queue.popleft()
        item = capabilities[name]
        deps = list(item.get('requires_capabilities', []))
        if 'provided_by' in item:
            deps.append(item['provided_by'])
        for dependency in deps:
            if dependency in capabilities and dependency not in paths:
                paths[dependency] = paths[name] + (dependency,)
                queue.append(dependency)
    return paths


def provider_candidates(capabilities: dict[str, dict], task_capability: str,
                        check_id: str) -> list[CandidateProvider]:
    """Return candidate declarations reachable from the requested task capability.

    Provider-local `requires_capabilities` must also exist in the robot's profile.
    These provider prerequisites affect eligibility, but DO NOT broaden task
    visibility to all unrelated provider declarations.
    """
    paths = capability_paths(capabilities, task_capability)
    candidates = []
    for owner, path in paths.items():
        providers = capabilities[owner].get('verification_support', {}).get('evidence_providers', [])
        for provider in providers:
            if check_id not in provider['supported_checks']:
                continue
            if not all(dep in capabilities for dep in provider.get('requires_capabilities', [])):
                continue
            candidates.append(CandidateProvider(owner, provider['provider_id'],
                                                provider['method'], path))
    return candidates


def enabled_rules(rule: dict) -> dict[str, dict[str, dict]]:
    """Phase -> enabled check_id -> check configuration (ignore disabled rules)."""
    return {
        phase: {name: config for name, config in rule[phase]['rules'].items()
                if config['enabled']}
        for phase in ('loading', 'delivery', 'completion', 'pre_lift', 'attachment',
                      'transfer', 'placement', 'release') if phase in rule
    }


def resolve_rule(capabilities: dict[str, dict], rule: dict) -> dict[str, dict[str, list[CandidateProvider]]]:
    """Return all static candidate matches per phase and enabled rule check."""
    target = TASK_CAPABILITY[rule['task_type']]
    return {
        phase: {check: provider_candidates(capabilities, target, check)
                for check in checks}
        for phase, checks in enabled_rules(rule).items()
    }
