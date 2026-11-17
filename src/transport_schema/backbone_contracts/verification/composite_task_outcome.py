"""Evidence-gated aggregation of independently verified child task executions.

This evaluator never authenticates child outcomes, sends a command, or infers
success from stage feedback. A trusted outcome registry must bind the inputs
and explicitly identify which execution results it has accepted.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Mapping, Sequence

from ..timestamps import parse_timestamp
from ..validation.composite_task_validator import CompositeExecutionValidator
from ..validation.task_contract_validator import TaskContractValidator


class CompositeTaskOutcomeEvaluator:
    """Aggregate exact child revisions, selected attempts and verified results."""

    def __init__(self, validator: TaskContractValidator | None = None):
        self.validator = validator or TaskContractValidator()
        self.executions = CompositeExecutionValidator()

    def evaluate(self, task: Mapping[str, Any], *, execution_id: str,
                 started_at: str, evaluated_at: str,
                 children: Sequence[Mapping[str, Any]] | None = None,
                 execution_bindings: Mapping[str, Any] | None = None,
                 child_outcomes: Mapping[str, Mapping[str, Any]] | None = None,
                 trusted_child_execution_ids: frozenset[str] = frozenset(),
                 profile: Mapping[str, Any] | None = None,
                 issue_policies: Mapping[str, Any] | None = None,
                 operating_context: Mapping[str, Any] | None = None,
                 capabilities: Mapping[str, Any] | None = None,
                 zones: Mapping[str, Any] | None = None,
                 resources: Mapping[str, Mapping[str, Any]] | None = None,
                 rules: Mapping[str, Mapping[str, Any]] | None = None,
                 verification_policy: Mapping[str, Any] | None = None,
                 verification_policies: Mapping[tuple[str, int], Mapping[str, Any]] | None = None,
                 verified_frames: frozenset[str] = frozenset(),
                 verified_zone_presence: frozenset[str] = frozenset(),
                 authorized_transit_zones: frozenset[str] = frozenset()) -> dict[str, Any]:
        now = parse_timestamp(evaluated_at)
        start = parse_timestamp(started_at)
        if start > now or not execution_id:
            raise ValueError('Parent execution identity and time interval required')
        contract = self.validator.check(task, children=list(children) if children is not None else None,
                                        profile=profile, issue_policies=issue_policies,
                                        operating_context=operating_context,
                                        capabilities=capabilities, zones=zones,
                                        resources=resources, rules=rules,
                                        verification_policy=verification_policy,
                                        verification_policies=verification_policies,
                                        verified_frames=verified_frames,
                                        verified_zone_presence=verified_zone_presence,
                                        authorized_transit_zones=authorized_transit_zones)
        result: dict[str, Any] = {
            'task_id': task.get('task_id'), 'task_revision': task.get('task_revision'),
            'execution_id': execution_id, 'robot_id': task.get('robot_id'),
            'contract': contract.to_dict(),
            'reporting': {'status': 'UNKNOWN', 'stages': [],
                          'meaning': 'Child execution results, not parent stage feedback'},
            'verification': {'status': 'UNKNOWN', 'checks': [], 'problems': []},
            'outcome': 'REVIEW_REQUIRED', 'runtime_admission': 'NOT_ASSESSED',
        }
        if not contract.valid:
            result['outcome'] = 'CONTRACT_INCONSISTENT'
            return result
        if execution_bindings is None:
            result['verification']['problems'].append('Parent execution bindings not supplied')
            return result
        binding_report = self.executions.check(task, execution_bindings,
                                               started_at=started_at, evaluated_at=evaluated_at)
        result['binding_validation'] = binding_report.to_dict()
        if execution_bindings.get('execution_id') != execution_id:
            result['verification']['problems'].append('Parent execution_id mismatch')
            result['outcome'] = 'CONTRACT_INCONSISTENT'
            return result
        if not binding_report.valid:
            result['verification']['problems'].append('Execution binding inconsistencies')
            result['outcome'] = 'CONTRACT_INCONSISTENT'
            return result
        by_step: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        for entry in execution_bindings['bindings']:
            by_step[entry['step_id']].append(entry)
        verified_finish: dict[str, Any] = {}
        selected: dict[str, Mapping[str, Any]] = {}
        problems: list[str] = []
        outcomes = child_outcomes or {}
        steps: list[dict[str, Any]] = []
        for step in task['steps']:
            name = step['step_id']
            attempts = sorted(by_step[name], key=lambda value: value['attempt'])
            successes = []
            for attempt in attempts:
                eid = attempt['execution_id']
                outcome = outcomes.get(eid)
                if eid not in trusted_child_execution_ids or not isinstance(outcome, Mapping):
                    continue
                ref = step['task_ref']
                if (any(outcome.get(key) != val for key, val in
                        (('task_id', ref['task_id']), ('task_revision', ref['task_revision']),
                         ('robot_id', task['robot_id']), ('execution_id', eid))) or
                        outcome.get('outcome') != 'VERIFIED_COMPLETED' or
                        outcome.get('contract', {}).get('decision') != 'VALID' or
                        outcome.get('verification', {}).get('status') != 'PASS' or
                        outcome.get('reporting', {}).get('status') != 'COMPLETED'):
                    continue
                try:
                    finished = parse_timestamp(outcome['evaluated_at'])
                    if not parse_timestamp(attempt['bound_at']) <= finished <= now:
                        continue
                except (ValueError, TypeError, KeyError):
                    continue
                successes.append((attempt, finished))
            if len(successes) > 1:
                problems.append(f'{name}: multiple trusted successful attempts; select one authoritatively')
            if len(successes) == 1:
                winner, finished = successes[0]
                selected[name] = winner
                verified_finish[name] = finished
                status = 'PASS'
                selected_execution = winner['execution_id']
            else:
                status = 'UNKNOWN'
                selected_execution = None
            steps.append({'step_id': name, 'status': status,
                          'attempts': [item['execution_id'] for item in attempts],
                          'accepted_execution_id': selected_execution})
        # Dependency edges must have been verified before a dependent attempt began.
        for step in task['steps']:
            name = step['step_id']
            if name not in selected:
                continue
            started_child = parse_timestamp(selected[name]['bound_at'])
            for prerequisite in step['depends_on']:
                completed = verified_finish.get(prerequisite)
                if completed is None or completed >= started_child:
                    problems.append(f'{name}: prerequisite {prerequisite} not verified before child binding')
        all_pass = bool(steps) and all(s['status'] == 'PASS' for s in steps) and not problems
        result['reporting'] = {'status': 'COMPLETED' if all_pass else 'UNKNOWN', 'stages': steps,
                               'meaning': 'Independently evaluated child outcomes'}
        result['verification'] = {'status': 'PASS' if all_pass else 'UNKNOWN',
                                  'checks': steps, 'problems': problems,
                                  'trusted_child_execution_count': len(trusted_child_execution_ids)}
        if all_pass and contract.decision == 'VALID':
            result['outcome'] = 'VERIFIED_COMPLETED'
        elif all_pass:
            result['outcome'] = 'REPORTED_COMPLETE_UNVERIFIED'
        return result
