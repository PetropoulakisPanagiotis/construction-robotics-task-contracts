"""Execution-linked check assessments; missing/conflicting observations remain UNKNOWN.

The caller must supply trusted provider observations and immutable task expectations.
This library never queries robots and does not treat capability declarations as evidence.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import isfinite
from typing import Any, Mapping, Sequence

from ..timestamps import parse_timestamp
from ..resolution.providers.verification import enabled_rules, provider_candidates, TASK_CAPABILITY
from ..validation.pose_checks import position_error_m, orientation_error_rad


@dataclass(frozen=True)
class CheckResult:
    phase: str
    check_id: str
    status: str
    evidence_ids: tuple[str, ...]
    reason: str


@dataclass(frozen=True)
class PhaseVerification:
    task_id: str
    task_revision: str | int
    execution_id: str
    robot_id: str
    phase: str
    status: str
    checks: tuple[CheckResult, ...]


def _finite_number(value: Any) -> bool:
    return (not isinstance(value, bool) and isinstance(value, (float, int))
            and isfinite(value))


def _compare(check_id: str, config: Mapping[str, Any], expected: Any, observed: Any) -> str:
    """Evaluate only supported deterministic comparisons; no VLM inference."""
    try:
        if check_id == 'goal_position':
            tol = config.get('tolerance_m')
            if not _finite_number(tol) or tol < 0:
                return 'UNKNOWN'
            return 'PASS' if position_error_m(expected, observed,
                                              config.get('axes', 'xy')) <= tol else 'FAIL'
        if check_id == 'goal_orientation':
            tol = config.get('tolerance_rad')
            if not _finite_number(tol) or tol < 0:
                return 'UNKNOWN'
            return 'PASS' if orientation_error_rad(expected, observed,
                                                  config.get('comparison', 'yaw')) <= tol else 'FAIL'
        if check_id == 'robot_stopped':
            required = ('linear_tolerance_mps', 'angular_tolerance_radps',
                        'min_stable_duration_s')
            if any(not _finite_number(config.get(k)) or config[k] < 0 for k in required):
                return 'UNKNOWN'
            values = (observed['linear_speed_mps'], observed['angular_speed_radps'],
                      observed['stable_duration_s'])
            if not all(_finite_number(v) for v in values):
                return 'UNKNOWN'
            return ('PASS' if abs(values[0]) <= config['linear_tolerance_mps'] and
                    abs(values[1]) <= config['angular_tolerance_radps'] and
                    values[2] >= config['min_stable_duration_s'] else 'FAIL')
        if check_id in ('payload_at_destination', 'destination_handover'):
            # Requires direct destination-linked identity/receipt evidence. A
            # carrier-empty observation cannot satisfy either outcome.
            if not isinstance(observed, dict) or not isinstance(expected, dict):
                return 'UNKNOWN'
            for key in ('payload_id', 'destination_ref'):
                if not observed.get(key) or not expected.get(key):
                    return 'UNKNOWN'
            if observed.get('verified_at_destination') is not True:
                return 'FAIL' if observed.get('verified_at_destination') is False else 'UNKNOWN'
            return ('PASS' if all(observed[key] == expected[key]
                                  for key in ('payload_id', 'destination_ref')) else 'FAIL')
        # Unambiguous scalar equality only. No inferred masses, physical
        # containment, or software-supplied PASS strings are accepted.
        if isinstance(expected, (str, bool, int, float)) and isinstance(observed, type(expected)):
            if isinstance(expected, (int, float)) and not isinstance(expected, bool) and isinstance(observed, bool):
                return 'UNKNOWN'
            if not isinstance(expected, bool) and isinstance(expected, (float, int)) and (not _finite_number(expected) or
                                                      not _finite_number(observed)):
                return 'UNKNOWN'
            return 'PASS' if observed == expected else 'FAIL'
    except (KeyError, ValueError, TypeError, OverflowError):
        return 'UNKNOWN'
    return 'UNKNOWN'


def verify_phase(rule: Mapping[str, Any], capabilities: Mapping[str, Any], *,
                 phase: str, task_id: str, task_revision: str | int, execution_id: str,
                 robot_id: str, expected: Mapping[str, Any],
                 observations: Sequence[Mapping[str, Any]],
                 now: datetime, max_age_s: float,
                 trusted_evidence_ids: frozenset[str]) -> PhaseVerification:
    """Compute a fail-closed result from provider-bound, execution-linked observations.

    `trusted_evidence_ids` must come from an external authenticated evidence
    ingest path. A static payload, candidate provider, or a claimed PASS status
    can never authenticate itself.
    """
    if not task_id or not task_revision or not execution_id or not robot_id:
        raise ValueError('All immutable task/execution/robot identities are required')
    if now.tzinfo is None or now.utcoffset() is None or not _finite_number(max_age_s) or max_age_s < 0:
        raise ValueError('Timezone-aware now and finite nonnegative max_age_s required')
    rules = enabled_rules(dict(rule)).get(phase)
    if rules is None:
        raise ValueError(f'Unrecognized or disabled rule phase: {phase}')
    target_capability = TASK_CAPABILITY[rule['task_type']]
    capability_profiles = capabilities.get('capability_profiles', {})
    evidence_counts: dict[str, int] = {}
    for evidence in observations:
        if not isinstance(evidence, Mapping):
            continue
        identity = evidence.get('evidence_id')
        if isinstance(identity, str) and identity in trusted_evidence_ids:
            evidence_counts[identity] = evidence_counts.get(identity, 0) + 1
    results = []
    for check_id, config in rules.items():
        candidates = provider_candidates(capability_profiles, target_capability, check_id)
        permitted = {(candidate.provider_id, candidate.method) for candidate in candidates}
        evaluations: list[tuple[str, str]] = []
        for evidence in observations:
            if not isinstance(evidence, Mapping):
                continue
            if (evidence.get('task_id') != task_id or
                evidence.get('task_revision') != task_revision or
                evidence.get('execution_id') != execution_id or
                evidence.get('robot_id') != robot_id or
                evidence.get('phase') != phase or evidence.get('check_id') != check_id):
                continue
            evidence_id = evidence.get('evidence_id')
            if not isinstance(evidence_id, str) or not evidence_id.strip():
                continue
            if (evidence.get('provider_id'), evidence.get('method')) not in permitted:
                continue
            timestamp = evidence.get('observed_at')
            try:
                sampled = parse_timestamp(timestamp)
                age = (now - sampled).total_seconds()
                if age < 0 or age > max_age_s:
                    continue
            except (ValueError, TypeError, AttributeError, OverflowError):
                continue
            if evidence_id not in trusted_evidence_ids or evidence_counts[evidence_id] != 1:
                # The record cannot authenticate itself through a JSON field.
                continue
            if check_id not in expected and check_id != 'cosmetic_condition':
                continue
            criterion = config.get('expected') if check_id == 'cosmetic_condition' else expected[check_id]
            verdict = _compare(check_id, config, criterion, evidence.get('observed'))
            evaluations.append((evidence_id, verdict))
        statuses = {status for _, status in evaluations}
        if not evaluations:
            status = 'UNKNOWN'
            reason = 'No fresh, provider-matched, authenticated evidence'
        elif len(statuses) != 1:
            status = 'UNKNOWN'
            reason = 'Contradictory or indeterminate evidence'
        else:
            status = next(iter(statuses))
            reason = 'Evidence compared with task expectation' if status != 'UNKNOWN' else 'Unverifiable observation'
        results.append(CheckResult(phase, check_id, status,
                                   tuple(identity for identity, _ in evaluations), reason))
    overall = ('FAIL' if any(c.status == 'FAIL' for c in results) else
               'UNKNOWN' if not results or any(c.status == 'UNKNOWN' for c in results) else 'PASS')
    if rule['task_type'] == 'transport' and phase in ('delivery', 'completion'):
        destination_checks = ('payload_at_destination', 'destination_handover')
        if not any(result.check_id in destination_checks and result.status == 'PASS'
                   for result in results):
            overall = 'UNKNOWN' if overall == 'PASS' else overall
    return PhaseVerification(task_id, task_revision, execution_id, robot_id,
                             phase, overall, tuple(results))
