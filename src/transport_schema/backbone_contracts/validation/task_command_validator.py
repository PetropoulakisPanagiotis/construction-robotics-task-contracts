"""Command consistency and state-aware preflight; never command dispatch or safety approval."""
from __future__ import annotations

from typing import Any, Mapping, Sequence
import math

from ..timestamps import parse_timestamp
from .schema_validator import SchemaValidator
from .robot_state_validator import RobotStateValidator


LEGAL_STATES = {'START': ('READY',), 'PAUSE': ('RUNNING',),
                'RESUME': ('PAUSED',), 'CANCEL': ('READY', 'STARTING', 'RUNNING', 'PAUSING', 'PAUSED', 'RESUMING')}
MOTION_START_ACTIONS = frozenset(('START', 'RESUME'))


class TaskCommandValidator:
    """Check command identity, lifecycle and the last observed robot-state snapshot.

    An offline snapshot is neither authenticated nor an admission decision. The
    executor must recheck current state and local safety immediately at dispatch.
    """

    def __init__(self):
        self.schemas = SchemaValidator()

    def _state_findings(self, state: Mapping[str, Any] | None, task: Mapping[str, Any],
                        action: str, now: str, max_state_age_s: float) -> tuple[list[dict], list[dict]]:
        """Return definite blockers and review/warning findings; do not infer capabilities."""
        blocking: list[dict] = []
        other: list[dict] = []
        starts = action in MOTION_START_ACTIONS

        def add(code: str, message: str, *, block: bool = False,
                review: bool = False) -> None:
            item = {'code': code, 'severity': 'ERROR' if block else 'UNKNOWN' if review else 'WARNING',
                    'message': message, 'blocking': block, 'review_required': review}
            (blocking if block else other).append(item)

        if state is None:
            add('COMMAND.ROBOT_STATE_MISSING',
                'No current robot-state snapshot supplied; execution state and local safety must be checked',
                review=starts)
            return blocking, other

        state_validator = RobotStateValidator(self.schemas)
        context = state_validator.make_context(
            expected_robot_id=task['robot_id'], now=parse_timestamp(now),
            max_age_s=max_state_age_s, require_fresh_observations=True,
            max_observation_age_s=max_state_age_s)
        report = state_validator.check(state, context=context)
        invalid = [finding for finding in report.findings if finding.blocking or
                   finding.severity in ('ERROR', 'UNKNOWN')]
        if invalid:
            codes = ', '.join(sorted({f.code for f in invalid}))
            add('COMMAND.ROBOT_STATE_UNVERIFIED',
                f'Robot-state validation has unresolved findings ({codes}); snapshot cannot establish readiness',
                review=starts)
            if not starts:
                return blocking, other
        # Structural errors must never be followed by field lookups.
        if not self.schemas.check(state, 'robot_state.schema.json').valid:
            return blocking, other
        if state['robot_id'] != task['robot_id']:
            add('COMMAND.ROBOT_ID_MISMATCH', 'Robot snapshot belongs to another robot',
                review=starts)
            return blocking, other

        execution = state.get('current_execution')
        if execution is not None:
            mismatched = [field for field in ('task_id', 'task_revision')
                          if execution[field] != task[field]]
            if mismatched:
                add('COMMAND.ACTIVE_TASK_CONFLICT',
                    'Robot current_execution does not match task: ' + ', '.join(mismatched), block=starts)
            expected_status = 'READY' if action == 'START' else 'PAUSED' if action == 'RESUME' else None
            if expected_status is not None and execution['status'] != expected_status:
                add('COMMAND.EXECUTION_STATUS_CONFLICT',
                    f'{action} requires current_execution.status {expected_status}, '
                    f'reported {execution["status"]}', block=True)
        operational = state['operational_state']
        if starts:
            expected = 'READY' if action == 'START' else 'PAUSED'
            if operational in ('ESTOP', 'FAULT'):
                add('COMMAND.ROBOT_NOT_OPERATIONAL',
                    f'{action} cannot proceed while robot operational_state is {operational}', block=True)
            elif operational != expected:
                add('COMMAND.ROBOT_STATE_CONFLICT',
                    f'{action} expects robot operational_state {expected}, reported {operational}',
                    review=operational == 'UNKNOWN', block=operational != 'UNKNOWN')
        elif action == 'PAUSE' and operational not in ('EXECUTING', 'UNKNOWN'):
            add('COMMAND.OPERATIONAL_LIFECYCLE_MISMATCH',
                f'PAUSE targets an executing task, but robot operational_state is {operational}; '
                'verify latest executor state without suppressing a safe stop')

        faults = state['faults']
        if faults['status'] == 'UNKNOWN':
            add('COMMAND.FAULT_STATUS_UNKNOWN', 'Fault status is UNKNOWN', review=starts)
        else:
            severe = [f for f in faults['active'] if f['severity'] in ('ERROR', 'CRITICAL')]
            if severe:
                add('COMMAND.ACTIVE_FAULTS', 'Robot reports ERROR/CRITICAL faults', block=starts)
            elif faults['active']:
                add('COMMAND.ACTIVE_WARNINGS', 'Robot reports active warning-level faults')

        power = state.get('power')
        if power and power['status'] == 'CRITICAL':
            add('COMMAND.CRITICAL_POWER', 'Robot reports critical power state', block=starts)
        elif power and power['status'] == 'UNKNOWN':
            add('COMMAND.POWER_UNKNOWN', 'Power status is unknown', review=starts)
        elif power and power['status'] == 'DEGRADED':
            add('COMMAND.POWER_DEGRADED', 'Power is degraded; check task feasibility')

        if starts and task['task_type'] == 'lifting':
            add('COMMAND.LIFTING_RUNTIME_ADMISSION_REQUIRED',
                'Lifting requires separately verified crane-local admission and execution control',
                review=True)
        base = state['subsystems'].get('mobile_base')
        requires_base = task['task_type'] in ('navigation', 'transport')
        if requires_base and starts and not base:
            add('COMMAND.BASE_NOT_REPORTED',
                'Navigation/transport requires a reported mobile-base controller', block=True)
        if base:
            if requires_base and starts:
                control = base['control_state']
                if control in ('DISABLED', 'FAULT'):
                    add('COMMAND.BASE_CONTROLLER_UNAVAILABLE',
                        f'Mobile-base controller is {control}', block=True)
                elif control != 'ENABLED':
                    add('COMMAND.BASE_CONTROLLER_UNKNOWN',
                        'Mobile-base controller readiness is unknown', review=True)
                motion = base['motion_state']
                if motion == 'MOVING':
                    add('COMMAND.BASE_NOT_STOPPED',
                        'Base is moving at START/RESUME preflight; safe motion transition is not established',
                        block=True)
                elif motion == 'UNKNOWN':
                    add('COMMAND.BASE_MOTION_UNKNOWN',
                        'Base stopped-state has not been established', review=True)
                localization = base['localization']['status']
                if localization == 'LOST':
                    add('COMMAND.LOCALIZATION_LOST', 'Mobile-base localization is lost', block=True)
                elif localization == 'UNKNOWN':
                    add('COMMAND.LOCALIZATION_UNKNOWN',
                        'Mobile-base localization is unknown', review=True)
                elif localization == 'DEGRADED':
                    add('COMMAND.LOCALIZATION_DEGRADED',
                        'Mobile-base localization is degraded; independent task admission required',
                        review=True)
            elif base['control_state'] in ('DISABLED', 'FAULT'):
                add('COMMAND.BASE_CONTROL_REPORTED_UNAVAILABLE',
                    'Base controller unavailable; PAUSE/CANCEL still needs executor handling')
        return blocking, other

    def check(self, command: Mapping[str, Any], task: Mapping[str, Any], *,
              execution_id: str, current_state: str, now: str,
              max_age_s: float, known_commands: Sequence[Mapping[str, Any]] = (),
              parent_task: Mapping[str, Any] | None = None,
              parent_bindings: Mapping[str, Any] | None = None,
              step_id: str | None = None,
              robot_state: Mapping[str, Any] | None = None,
              max_state_age_s: float = 5.0) -> dict[str, Any]:
        problems = [f.message for f in self.schemas.check(command, 'command.schema.json').findings]
        problems += ['task invalid: ' + f.message for f in self.schemas.check(task, 'task.schema.json').findings]
        if problems:
            return {'status': 'REJECTED', 'reasons': problems, 'findings': [],
                    'runtime_command_issued': False, 'dispatch_authorized': False}
        for key, value in (('task_id', task['task_id']), ('task_revision', task['task_revision']),
                           ('robot_id', task['robot_id']), ('execution_id', execution_id)):
            if command[key] != value:
                problems.append(key + ': immutable identity mismatch')
        if not isinstance(max_age_s, (int, float)) or isinstance(max_age_s, bool) or not math.isfinite(max_age_s) or max_age_s <= 0:
            problems.append('invalid command freshness limit')
        if not isinstance(max_state_age_s, (int, float)) or isinstance(max_state_age_s, bool) or not math.isfinite(max_state_age_s) or max_state_age_s <= 0:
            problems.append('invalid robot-state freshness limit')
        if not problems:
            try:
                age = (parse_timestamp(now) - parse_timestamp(command['issued_at'])).total_seconds()
                if not 0 <= age <= max_age_s:
                    problems.append('command timestamp stale or in future')
            except (ValueError, TypeError):
                problems.append('invalid command timestamp')
        if not isinstance(known_commands, Sequence) or isinstance(known_commands, (str, bytes)) or any(
                not isinstance(item, Mapping) for item in known_commands):
            problems.append('known_commands must be a sequence of command objects')
            known = []
        else:
            known = [item for item in known_commands if item.get('command_id') == command['command_id']]
        if known:
            if any(item != command for item in known):
                problems.append('conflicting duplicate command_id')
            elif not problems:
                return {'status': 'DUPLICATE', 'reasons': ['Already recorded; do not execute again'],
                        'runtime_command_issued': False, 'dispatch_authorized': False}
        # Optional coordinator-owned binding verifies child routing. No inference
        # from child task_id alone: the same task may be used in several steps.
        if any(value is not None for value in (parent_task, parent_bindings, step_id)):
            if parent_task is None or parent_bindings is None or not step_id:
                problems.append('Incomplete parent task/execution/step association')
            else:
                from .composite_task_validator import CompositeExecutionValidator
                binding_report = CompositeExecutionValidator().check(parent_task, parent_bindings)
                if not binding_report.valid:
                    problems.append('Invalid parent execution bindings')
                elif not any(s['step_id'] == step_id and
                             s['task_ref']['task_id'] == task['task_id'] and
                             s['task_ref']['task_revision'] == task['task_revision']
                             for s in parent_task['steps']):
                    problems.append('Child is not the referenced step task revision')
                elif not any(e['step_id'] == step_id and
                             e['task_id'] == task['task_id'] and
                             e['task_revision'] == task['task_revision'] and
                             e['execution_id'] == execution_id
                             for e in parent_bindings['bindings']):
                    problems.append('Child execution not bound to parent step')
        if (current_state != command['expected_state'] or
                current_state not in LEGAL_STATES[command['action']]):
            problems.append('stale precondition or illegal command transition')
        if robot_state is not None and isinstance(robot_state, Mapping):
            active = robot_state.get('current_execution')
            if isinstance(active, Mapping) and active.get('execution_id') != execution_id:
                problems.append('robot current_execution execution_id mismatch')
        composite = task['task_type'] == 'composite'
        findings: list[dict] = []
        if not composite and not problems:
            blocks, others = self._state_findings(robot_state, task, command['action'],
                                                  now, max_state_age_s)
            findings = blocks + others
        reasons = problems + [f['message'] for f in findings if f['blocking'] or f['review_required']]
        if problems or any(f['blocking'] for f in findings):
            status = 'REJECTED'
        elif any(f['review_required'] for f in findings):
            status = 'REVIEW_REQUIRED'
        else:
            status = 'ELIGIBLE_FOR_COORDINATOR_REVIEW' if composite else 'ELIGIBLE_FOR_EXECUTOR_REVIEW'
        return {'status': status, 'target': 'BACKBONE_COORDINATOR' if composite else 'TASK_EXECUTOR',
                'motion_command_permitted': False if composite else None,
                'dispatch_authorized': False, 'robot_state_trust': 'UNAUTHENTICATED_OFFLINE' if robot_state is not None else 'NOT_SUPPLIED',
                'reasons': reasons, 'findings': findings, 'runtime_command_issued': False,
                'acknowledgement_required': True}
