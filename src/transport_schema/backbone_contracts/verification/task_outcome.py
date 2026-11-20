"""Read-only evaluation of task consistency, executor reports and verification.

The three results have different authorities. Only trusted evidence ingestion may
populate trusted_evidence_ids; feedback never authenticates itself. Offline CLI
passes an empty trust set. This module sends no robot commands.
"""
from __future__ import annotations

from collections import Counter
from hashlib import sha256
import json
from datetime import datetime
from math import isfinite
from typing import Any, Mapping, Sequence

from ..timestamps import parse_timestamp
from ..models.feedback import TaskFeedback
from ..validation.schema_validator import SchemaValidator
from ..validation.task_contract_validator import TaskContractValidator
from .evidence import _compare, verify_phase
from .evidence_adapter import EvidenceRecordAdapter


class TaskOutcomeEvaluator:
    """Evaluate a single immutable task revision and one execution ID."""

    def __init__(self, validator: TaskContractValidator | None = None):
        self.validator = validator or TaskContractValidator()
        self.schemas = SchemaValidator()

    def evaluate_from_catalog(self, task: Mapping[str, Any], catalog: Any, **kwargs) -> dict[str, Any]:
        """Evaluate stored event history; caller still supplies trusted evidence IDs."""
        history = catalog.execution_history(task['task_id'], task['task_revision'],
                                            kwargs['execution_id'], task['robot_id'])
        if 'evidence_records' in kwargs:
            raise ValueError('Catalog evaluation owns evidence_records input')
        return self.evaluate(task, history['feedback'], evidence_records=history['evidence_records'],
                             **kwargs)

    @staticmethod
    def _stages(task: Mapping[str, Any]) -> list[tuple[str, str | None]]:
        kind = task['task_type']
        if kind == 'navigation':
            return [('navigating', None)]
        if kind == 'inspection':
            return ([('navigating', None)] if task['acquisition']['mode'] == 'at_robot_goal'
                    else []) + [('acquiring_data', None)]
        if kind == 'transport':
            return [('navigating', 'source'), ('loading', None),
                    ('navigating', 'destination'), ('unloading', None)]
        raise ValueError('Composite tasks have no robot-executable stages')

    def evaluate(self, task: Mapping[str, Any], feedback: Sequence[Mapping[str, Any]], *,
                 execution_id: str, started_at: str, evaluated_at: str,
                 max_feedback_age_s: float, profile: Mapping[str, Any] | None = None,
                 capabilities: Mapping[str, Any] | None = None,
                 zones: Mapping[str, Any] | None = None,
                 resources: Mapping[str, Mapping[str, Any]] | None = None,
                 rules: Mapping[str, Mapping[str, Any]] | None = None,
                 issue_policies: Mapping[str, Any] | None = None,
                 operating_context: Mapping[str, Any] | None = None,
                 verification_policy: Mapping[str, Any] | None = None,
                 verification_policies: Mapping[tuple[str, int], Mapping[str, Any]] | None = None,
                 observations: Sequence[Mapping[str, Any]] = (),
                 evidence_records: Sequence[Mapping[str, Any]] = (),
                 evidence_bindings: Sequence[Mapping[str, Any]] = (),
                 trusted_evidence_ids: frozenset[str] = frozenset(),
                 reviews: Sequence[Mapping[str, Any]] = (),
                 trusted_review_ids: frozenset[str] = frozenset(),
                 authorized_review_actors: frozenset[str] = frozenset(),
                 authorized_receipt_actors: frozenset[str] = frozenset(),
                 verified_frames: frozenset[str] = frozenset(),
                 verified_zone_presence: frozenset[str] = frozenset(),
                 authorized_transit_zones: frozenset[str] = frozenset(),
                 children: Sequence[Mapping[str, Any]] | None = None,
                 execution_bindings: Mapping[str, Any] | None = None,
                 child_outcomes: Mapping[str, Mapping[str, Any]] | None = None,
                 trusted_child_execution_ids: frozenset[str] = frozenset()) -> dict[str, Any]:
        if task.get('task_type') == 'composite':
            if (not isinstance(max_feedback_age_s, (float, int)) or
                    isinstance(max_feedback_age_s, bool) or not isfinite(max_feedback_age_s) or
                    max_feedback_age_s <= 0):
                raise ValueError('Positive finite feedback freshness policy required')
            from .composite_task_outcome import CompositeTaskOutcomeEvaluator
            if feedback or observations or evidence_records or evidence_bindings:
                raise ValueError('Composite task cannot consume child or parent stage feedback directly')
            return CompositeTaskOutcomeEvaluator(self.validator).evaluate(
                task, execution_id=execution_id, started_at=started_at, evaluated_at=evaluated_at,
                children=children, execution_bindings=execution_bindings,
                child_outcomes=child_outcomes, trusted_child_execution_ids=trusted_child_execution_ids,
                profile=profile, issue_policies=issue_policies, operating_context=operating_context,
                capabilities=capabilities, zones=zones, resources=resources, rules=rules,
                verification_policy=verification_policy,
                verification_policies=verification_policies, verified_frames=verified_frames,
                verified_zone_presence=verified_zone_presence,
                authorized_transit_zones=authorized_transit_zones)
        if (not execution_id or not isinstance(max_feedback_age_s, (float, int)) or
                isinstance(max_feedback_age_s, bool) or not isfinite(max_feedback_age_s) or
                max_feedback_age_s <= 0):
            raise ValueError('Exact execution_id and positive finite feedback max age required')
        start, now = parse_timestamp(started_at), parse_timestamp(evaluated_at)
        if start > now:
            raise ValueError('Execution start is later than evaluation time')
        if any(not isinstance(observation, Mapping) for observation in observations):
            raise ValueError('Observation records must be mappings')
        if verification_policy is None and verification_policies is not None:
            ref = task.get('verification_policy_ref')
            if isinstance(ref, Mapping):
                verification_policy = verification_policies.get(
                    (ref.get('policy_id'), ref.get('policy_revision')))
        contract = self.validator.check(task, profile=profile, capabilities=capabilities,
                                        zones=zones, resources=resources, rules=rules,
                                        issue_policies=issue_policies,
                                        operating_context=operating_context,
                                        verification_policy=verification_policy,
                                        verification_policies=verification_policies,
                                        verified_frames=verified_frames,
                                        verified_zone_presence=verified_zone_presence,
                                        authorized_transit_zones=authorized_transit_zones)
        result: dict[str, Any] = {
            'task_id': task.get('task_id'), 'task_revision': task.get('task_revision'),
            'execution_id': execution_id, 'robot_id': task.get('robot_id'),
            'started_at': started_at, 'evaluated_at': evaluated_at,
            'contract': contract.to_dict(), 'reporting': {'status': 'UNKNOWN', 'stages': []},
            'verification': {'status': 'UNKNOWN', 'checks': []},
            'outcome': 'REVIEW_REQUIRED', 'runtime_admission': 'NOT_ASSESSED',
        }
        if not contract.valid:
            result['outcome'] = 'CONTRACT_INCONSISTENT'
            return result
        if task['task_type'] == 'lifting':
            # Lifting-specific live evidence comparison/receipt authorization is not
            # implemented by the existing ground-transport evaluator. Fail closed.
            result['verification']['problems'] = [
                'Lifting execution verification requires a dedicated trusted-evidence evaluator'
            ]
            return result
        adapted, adaptation_problems = EvidenceRecordAdapter().adapt(
            evidence_records, evidence_bindings, task=task, execution_id=execution_id,
            started_at=started_at, evaluated_at=evaluated_at)
        observations = [*observations, *adapted]
        problems: list[str] = []
        events: dict[str, Mapping[str, Any]] = {}
        for event in feedback:
            report = self.schemas.check(event, 'feedback.schema.json')
            if report.valid:
                report.extend(TaskFeedback(event, validate=False).check_local())
            if not report.valid:
                problems.append('Invalid feedback event: ' + report.findings[0].message)
                continue
            if any(event.get(key) != value for key, value in (
                    ('task_id', task['task_id']), ('task_revision', task['task_revision']),
                    ('robot_id', task['robot_id']), ('execution_id', execution_id))):
                problems.append('Feedback identity/revision/execution mismatch: ' + event['event_id'])
                continue
            try:
                observed = parse_timestamp(event['event_at'])
            except (TypeError, ValueError):
                problems.append('Invalid feedback timestamp: ' + event['event_id'])
                continue
            # Feedback timestamps do not make an embedded sensor snapshot fresh.
            # Keep the sample-time check separate from the stage reporting time.
            goal_error = event.get('data', {}).get('goal_error')
            if isinstance(goal_error, dict):
                try:
                    captured = parse_timestamp(goal_error['observed_at'])
                    if (captured < start or captured > observed or
                            (observed - captured).total_seconds() > max_feedback_age_s):
                        problems.append('Stale or inconsistent goal-error snapshot: ' + event['event_id'])
                        continue
                except (KeyError, TypeError, ValueError):
                    problems.append('Goal-error snapshot lacks valid timestamp: ' + event['event_id'])
                    continue
            if event['event_type'] == 'observation':
                try:
                    captured = parse_timestamp(event['data'].get('produced_at',
                                                                   event['data'].get('observed_at')))
                    if (captured < start or captured > observed or
                            (observed - captured).total_seconds() > max_feedback_age_s):
                        problems.append('Stale or inconsistent observation: ' + event['event_id'])
                        continue
                except (KeyError, TypeError, ValueError):
                    problems.append('Observation lacks valid capture time: ' + event['event_id'])
                    continue
            if observed < start or observed > now:
                problems.append('Feedback outside execution interval: ' + event['event_id'])
                continue
            previous = events.get(event['event_id'])
            if previous is not None and previous != event:
                problems.append('Conflicting duplicate event_id: ' + event['event_id'])
            elif previous is None:
                events[event['event_id']] = event
        if task['task_type'] == 'inspection':
            from ..validation.inspection_feedback_links import inspection_feedback_problems
            problems.extend(inspection_feedback_problems(
                task, list(events.values()), capabilities=capabilities,
                max_input_age_s=max_feedback_age_s))
        stage_results: list[dict[str, Any]] = []
        last_completed: datetime | None = None
        for name, target in self._stages(task):
            candidates = [e for e in events.values() if e['event_type'] == 'stage' and
                          e.get('stage') == name and
                          (target is None or e.get('data', {}).get('navigation_target') == target)]
            candidates.sort(key=lambda e: (parse_timestamp(e['event_at']), e['event_id']))
            if not candidates:
                stage_results.append({'stage': name, 'target': target, 'state': 'UNKNOWN'})
                continue
            latest = candidates[-1]
            state = latest['stage_state']
            stamp = parse_timestamp(latest['event_at'])
            if any(e['event_at'] == latest['event_at'] and e['stage_state'] != state for e in candidates):
                problems.append('Conflicting simultaneous stage reports: ' + name)
                state = 'UNKNOWN'
            if state == 'COMPLETED':
                if last_completed is not None and stamp <= last_completed:
                    problems.append('Completed stages out of order')
                    state = 'UNKNOWN'
                last_completed = stamp
            stage_results.append({'stage': name, 'target': target,
                                  'state': state, 'event_id': latest['event_id'],
                                  'completed_at': latest['event_at'] if state == 'COMPLETED' else None})
        stage_states = [stage['state'] for stage in stage_results]
        reported = ('FAILED' if 'FAILED' in stage_states else
                    'COMPLETED' if stage_states and all(s == 'COMPLETED' for s in stage_states)
                    else 'RUNNING' if 'RUNNING' in stage_states else 'UNKNOWN')
        if problems:
            reported = 'INVALID'
        result['reporting'] = {'status': reported, 'stages': stage_results, 'problems': problems}
        # A completed stage anchors the evidence window at the physical checkpoint.
        # Historical observations are never made fresh by the final evaluation time.
        checkpoint_times: dict[str, str] = {}
        for stage in stage_results:
            if stage['state'] != 'COMPLETED':
                continue
            stamp = stage['completed_at']
            if task['task_type'] == 'transport':
                if stage['stage'] == 'loading':
                    for unit in task['payload']['load_units']:
                        checkpoint_times['loading:' + unit['load_unit_id']] = stamp
                elif stage['stage'] == 'unloading':
                    for unit in task['payload']['load_units']:
                        checkpoint_times['delivery:' + unit['load_unit_id']] = stamp
                elif stage['target'] == 'source':
                    checkpoint_times['source_arrival'] = stamp
                elif stage['target'] == 'destination':
                    checkpoint_times['destination_arrival'] = stamp
            elif stage['stage'] == 'navigating':
                checkpoint_times['navigation_arrival' if task['task_type'] == 'navigation'
                                 else 'inspection_arrival'] = stamp
            elif stage['stage'] == 'acquiring_data':
                for request in (task['acquisition'].get('sensor_requests', []) +
                                task.get('analysis_requests', [])):
                    checkpoint_times['inspection:' + request['request_id']] = stamp
        result['reporting']['checkpoint_times'] = checkpoint_times

        # Cross-check typed feedback values against task intent before granting
        # credibility. These are reported assessments, NOT trusted physical proof.
        comparisons = self._reported_value_consistency(task, events.values())
        result['reporting']['value_consistency'] = comparisons

        issues = [event for event in events.values() if event['event_type'] == 'issue']
        issue_index = {p['issue_code']: p for p in (issue_policies or {}).get('policies', [])}
        blocking_issues = []
        for event in issues:
            data = event.get('data', {})
            policy = issue_index.get(data.get('issue_code'))
            if policy is not None and ('applies_to_task_types' in policy and
                    task['task_type'] not in policy['applies_to_task_types']):
                policy = None
            if (policy is None or policy.get('response') != 'record' or
                    policy.get('severity') == 'critical'):
                blocking_issues.append(event['event_id'])
        result['reporting']['blocking_issue_events'] = blocking_issues

        checks: list[dict[str, Any]] = []
        evaluation_errors: list[str] = list(adaptation_problems)
        if task['task_type'] == 'inspection':
            for request in task.get('analysis_requests', []):
                matching = [e for e in events.values() if e.get('event_type') == 'observation' and
                            e.get('stage') == 'acquiring_data' and
                            e.get('data', {}).get('request_id') == request['request_id'] and
                            e.get('data', {}).get('source_ref') == request['source_ref']]
                if not matching:
                    evaluation_errors.append('Missing processing result for ' + request['request_id'])
                for event in matching:
                    missing = set(event['data']['input_evidence_refs']) - trusted_evidence_ids
                    if missing:
                        evaluation_errors.append('Untrusted processing inputs for ' + request['request_id'] +
                                                 ': ' + ', '.join(sorted(missing)))
        def within_execution(observation: Mapping[str, Any]) -> bool:
            try:
                return start <= parse_timestamp(observation['observed_at']) <= now
            except (KeyError, TypeError, ValueError, OverflowError, AttributeError):
                return False

        # Each rule reference is resolved exactly: no fallback to a similarly named rule.
        if capabilities is not None and rules is not None:
            plan = self._verification_plan(task)
            for spec in plan:
                rid, phase, checkpoint, expected = spec
                rule = rules.get(rid)
                if not rule or rule.get('task_type') != ('transport' if phase in ('loading','delivery') else
                                                         'inspection' if checkpoint.startswith('inspection:') else 'navigation'):
                    evaluation_errors.append('Missing/incompatible rule: ' + rid)
                    continue
                as_of = parse_timestamp(checkpoint_times.get(checkpoint, evaluated_at))
                relevant = [e for e in observations if e.get('checkpoint') == checkpoint
                            and within_execution(e) and
                            parse_timestamp(e['observed_at']) <= as_of]
                # An observation must bind to this exact checkpoint, and, for spatial
                # checks, to the task's frame. No inferred transform is permitted.
                goal_frame = expected.get('_frame_id')
                if goal_frame is not None:
                    relevant = [e for e in relevant if e.get('frame_id') == goal_frame]
                # Policy gates use the independent, bounded caller freshness limit;
                # no deprecated navigation-only policy or implicit evidence trust.
                max_age = max_feedback_age_s
                try:
                    output = verify_phase(rule, capabilities, phase=phase, task_id=task['task_id'],
                                          task_revision=task['task_revision'], execution_id=execution_id,
                                          robot_id=task['robot_id'], expected={k:v for k,v in expected.items() if k!='_frame_id'},
                                          observations=relevant, now=as_of, max_age_s=max_age,
                                          trusted_evidence_ids=trusted_evidence_ids)
                    checks.append({'checkpoint': checkpoint, 'evaluated_at': as_of.isoformat(),
                                   'rule_id': rid,
                                   'phase': phase, 'status': output.status,
                                   'checks': [vars(c) for c in output.checks]})
                except (KeyError, ValueError, TypeError) as exc:
                    evaluation_errors.append(f'{checkpoint}: {exc}')
        else:
            evaluation_errors.append('Capabilities and verification-rule documents required')
        later_findings = []
        if task['task_type'] == 'transport' and capabilities is not None and rules is not None:
            from ..resolution.providers.verification import provider_candidates
            for unit in task['payload']['load_units']:
                checkpoint = 'loading:' + unit['load_unit_id']
                if checkpoint not in checkpoint_times:
                    continue
                rule = rules.get(unit['verification_rule_id'], {})
                configs = rule.get('loading', {}).get('rules', {})
                for observation in observations:
                    check_id = observation.get('check_id')
                    if (observation.get('checkpoint') not in
                            (checkpoint, 'delivery:' + unit['load_unit_id']) or
                            check_id not in ('payload_secured', 'payload_in_transport_position') or
                            not isinstance(observation.get('evidence_id'), str) or
                            observation['evidence_id'] not in trusted_evidence_ids or
                            observation.get('phase') not in ('loading', 'delivery') or
                            any(observation.get(k) != v for k, v in (
                                ('task_id', task['task_id']), ('task_revision', task['task_revision']),
                                ('execution_id', execution_id), ('robot_id', task['robot_id']))) or
                            not within_execution(observation)):
                        continue
                    if parse_timestamp(observation['observed_at']) <= parse_timestamp(checkpoint_times[checkpoint]):
                        continue
                    allowed = {(p.provider_id, p.method) for p in
                               provider_candidates(capabilities.get('capability_profiles', {}),
                                                   'material_transport', check_id)}
                    if (observation.get('provider_id'), observation.get('method')) not in allowed:
                        continue
                    config = configs.get(check_id, {})
                    if not config.get('enabled'):
                        continue
                    status = _compare(check_id, config, True, observation.get('observed'))
                    later_findings.append({'evidence_id': observation['evidence_id'],
                                           'check_id': check_id, 'status': status})
                    if status != 'PASS':
                        evaluation_errors.append('Later payload-condition evidence requires reassessment: ' +
                                                 observation['evidence_id'])
        if task['task_type'] == 'transport':
            # Both loading checks and positive destination-linked verification
            # are required; carrier emptiness alone never proves delivery.
            positives = [r for r in checks if r['phase'] == 'delivery' and
                         any(c['check_id'] in ('payload_at_destination','destination_handover') and
                             c['status'] == 'PASS' for c in r['checks'])]
            if len(positives) != len(task['payload']['load_units']):
                evaluation_errors.append('Missing positive destination-linked proof for every load unit')
            if not authorized_receipt_actors:
                evaluation_errors.append('No externally authorized destination receipt actors')
            receipt_ids = Counter(e.get('evidence_id') for e in observations
                                  if isinstance(e.get('evidence_id'), str))
            # Identity- and destination-linked receipts must be signed/approved by
            # the caller's trusted actor registry; a plain feedback string is insufficient.
            for unit in task['payload']['load_units']:
                matching = [e for e in observations if e.get('checkpoint') == 'delivery:' + unit['load_unit_id']
                            and e.get('actor_id') in authorized_receipt_actors
                            and e.get('evidence_id') in trusted_evidence_ids
                            and receipt_ids[e['evidence_id']] == 1
                            and e.get('task_id') == task['task_id']
                            and e.get('task_revision') == task['task_revision']
                            and e.get('execution_id') == execution_id
                            and e.get('robot_id') == task['robot_id']
                            and e.get('phase') == 'delivery'
                            and e.get('check_id') in ('payload_at_destination', 'destination_handover')
                            and within_execution(e)
                            and parse_timestamp(e['observed_at']) <= parse_timestamp(
                                checkpoint_times.get('delivery:' + unit['load_unit_id'], evaluated_at))
                            and (parse_timestamp(checkpoint_times.get(
                                'delivery:' + unit['load_unit_id'], evaluated_at)) -
                                parse_timestamp(e['observed_at'])).total_seconds() <= max_feedback_age_s
                            and isinstance(e.get('observed'), dict)
                            and e['observed'].get('payload_id') == task['payload']['payload_id']
                            and e.get('observed', {}).get('destination_ref') == task['destination']['zone_ref']
                            and e.get('observed', {}).get('verified_at_destination') is True]
                if not matching:
                    evaluation_errors.append('Missing trusted destination receipt for unit ' + unit['load_unit_id'])
        statuses = [c['status'] for c in checks]
        verified = ('FAIL' if 'FAIL' in statuses else 'PASS' if statuses and
                    all(s == 'PASS' for s in statuses) and not evaluation_errors else 'UNKNOWN')
        def fingerprint(document: Mapping[str, Any]) -> str:
            return sha256(json.dumps(document, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode('utf-8')).hexdigest()
        result['verification'] = {'status': verified, 'checks': checks, 'problems': evaluation_errors,
                                  'later_findings': later_findings,
                                  'adapted_evidence_count': len(adapted),
                                  'trusted_evidence_count': len(trusted_evidence_ids),
                                  'rule_sha256': {key: fingerprint(rules[key]) for key in
                                                  {spec[0] for spec in self._verification_plan(task)}
                                                  if rules is not None and key in rules},
                                  'capabilities_sha256': fingerprint(capabilities)
                                  if capabilities is not None else None,
                                  'policy_sha256': fingerprint(verification_policy)
                                  if verification_policy is not None else None}
        gates = None
        if (verification_policy is not None and
                task.get('verification_policy_ref') is not None and contract.valid):
            from .policy_gates import VerificationGateEvaluator
            gates = VerificationGateEvaluator().evaluate(
                verification_policy, task, checks, rules=rules, execution_id=execution_id,
                max_age_s=max_feedback_age_s,
                started_at=started_at, evaluated_at=evaluated_at,
                observations=observations, trusted_evidence_ids=trusted_evidence_ids,
                reviews=reviews, trusted_review_ids=trusted_review_ids,
                authorized_review_actors=authorized_review_actors,
                checkpoint_times=checkpoint_times)
            result['verification']['gates'] = gates
        gate_ready = gates is not None and gates['decision'] in ('READY', 'READY_WITH_WARNINGS')
        verified_success = gate_ready and not evaluation_errors
        later_failure = any(item['status'] == 'FAIL' for item in later_findings)
        blocking_failure = gates is not None and any(
            r['handling'] == 'blocking' and r['assessment'] == 'FAIL'
            for r in gates['requirements'])
        if comparisons['status'] == 'INCONSISTENT':
            result['outcome'] = 'REPORTED_OBSERVATION_CONFLICT'
        elif reported == 'FAILED' or later_failure or blocking_failure or (gates is None and verified == 'FAIL'):
            result['outcome'] = 'FAILED'
        elif (reported == 'COMPLETED' and verified_success and not blocking_issues and
              not problems and contract.decision == 'VALID'):
            result['outcome'] = 'VERIFIED_COMPLETED'
        elif reported == 'COMPLETED':
            result['outcome'] = 'REPORTED_COMPLETE_UNVERIFIED'
        elif reported == 'RUNNING':
            result['outcome'] = 'IN_PROGRESS'
        return result

    @staticmethod
    def _reported_value_consistency(task: Mapping[str, Any],
                                    events: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        """Compare typed declarations only; never treat a matching value as proof."""
        expected: dict[tuple[str, str], Any] = {}
        if task['task_type'] == 'transport':
            for unit in task['payload']['load_units']:
                uid = unit['load_unit_id']
                for name, key in (('payload_presence', None), ('payload_quantity', 'quantity'),
                                  ('payload_type', 'type'), ('color', 'color')):
                    value = True if key is None else unit.get(key)
                    if value is not None:
                        expected[(uid, name)] = value
        comparisons = []
        for event in events:
            if event.get('event_type') != 'observation':
                continue
            data = event.get('data', {})
            key = (data.get('load_unit_id'), data.get('check_id'))
            if key in expected:
                observed = data.get('value')
                status = 'CONSISTENT' if type(observed) is type(expected[key]) and observed == expected[key] else 'INCONSISTENT'
                comparisons.append({'event_id': event['event_id'], 'check_id': key[1],
                                    'expected': expected[key], 'reported': observed, 'status': status})
            elif task['task_type'] == 'inspection':
                rid = data.get('request_id')
                matches = [r for r in task['acquisition'].get('sensor_requests', [])
                           if r['request_id'] == rid]
                if rid and matches:
                    request = matches[0]
                    status = ('CONSISTENT' if (data.get('sensor_ref') == request['sensor_ref'] and
                                               data.get('data_type') == request['data_type']) else 'INCONSISTENT')
                    comparisons.append({'event_id': event['event_id'], 'request_id': rid, 'status': status})
                matches = [r for r in task.get('analysis_requests', []) if r['request_id'] == rid]
                if rid and matches:
                    status = ('CONSISTENT' if data.get('source_ref') == matches[0]['source_ref']
                              else 'INCONSISTENT')
                    comparisons.append({'event_id': event['event_id'], 'request_id': rid, 'status': status})
        status = ('INCONSISTENT' if any(x['status'] == 'INCONSISTENT' for x in comparisons) else
                  'CONSISTENT' if comparisons else 'UNKNOWN')
        return {'status': status, 'comparisons': comparisons,
                'meaning': 'Executor-reported values only; not authenticated evidence'}

    @staticmethod
    def _verification_plan(task: Mapping[str, Any]) -> list[tuple[str, str, str, dict[str, Any]]]:
        def nav(goal, checkpoint):
            return (goal['navigation_verification_rule_id'], 'completion', checkpoint,
                    {'_frame_id':goal['frame_id'], 'goal_position':goal['position'],
                     'goal_orientation':goal['orientation'], 'robot_stopped': True})
        family = task['task_type']
        if family == 'navigation':
            return [nav(task['goal_pose'],'navigation_arrival')]
        if family == 'inspection':
            entries = [(r['verification_rule_id'], 'completion', 'inspection:'+r['request_id'],
                        {'requested_data_present':True}) for r in
                       (task['acquisition'].get('sensor_requests', []) + task.get('analysis_requests', []))]
            if task['acquisition']['mode'] == 'at_robot_goal':
                entries.insert(0,nav(task['acquisition']['robot_goal_pose'],'inspection_arrival'))
            return entries
        if family != 'transport':
            raise ValueError('Composite tasks have no direct verification checkpoint plan')
        result = [nav(task['source']['arrival_pose'],'source_arrival')]
        for unit in task['payload']['load_units']:
            result.append((unit['verification_rule_id'],'loading','loading:'+unit['load_unit_id'],
                           {'payload_presence':True,'payload_quantity':unit.get('quantity'),
                            'payload_type':unit.get('type'),'color':unit.get('color'),
                            'payload_in_transport_position':True,'payload_secured':True}))
        result.append(nav(task['destination']['arrival_pose'],'destination_arrival'))
        for unit in task['payload']['load_units']:
            receipt={'payload_id':task['payload']['payload_id'],
                     'destination_ref':task['destination']['zone_ref']}
            result.append((unit['verification_rule_id'],'delivery','delivery:'+unit['load_unit_id'],
                           {'payload_absent_from_carrier_after_unloading':True,
                            'payload_at_destination':receipt, 'destination_handover':receipt}))
        return result
