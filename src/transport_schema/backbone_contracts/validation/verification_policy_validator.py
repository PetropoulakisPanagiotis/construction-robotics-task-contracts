"""Cross-file verification-policy checks; never authorize execution or evidence."""
from __future__ import annotations

from typing import Any, Mapping

from ..resolution.providers.verification import enabled_rules
from ..types.enums import Severity
from .result import ValidationReport
from .schema_validator import SchemaValidator


# Physical obligations cannot be weakened by an application warning policy.
BLOCKING_CHECKS = {'payload_secured', 'payload_in_transport_position', 'robot_stopped',
                   'load_identity', 'mass_and_capacity_compatible', 'rigging_confirmed',
                   'transfer_within_limits', 'load_at_destination', 'load_supported_and_released'}
PROTECTED_CHECKS = BLOCKING_CHECKS | {
    'payload_presence', 'payload_type', 'payload_quantity', 'material',
    'payload_at_destination', 'destination_handover', 'goal_position', 'goal_orientation',
}


class VerificationPolicyValidator:
    """Validate exact task/rule targets, dependencies, gates and safety floors."""

    def __init__(self, schemas: SchemaValidator | None = None):
        self.schemas = schemas or SchemaValidator()

    @staticmethod
    def is_protected(task: Mapping[str, Any], target: Mapping[str, Any]) -> bool:
        """A declared color is identity-critical for its particular load unit."""
        check = target['check_id']
        if check in PROTECTED_CHECKS:
            return True
        return (check == 'color' and target['kind'] == 'load_unit' and any(
            unit['load_unit_id'] == target['load_unit_id'] and unit.get('color') is not None
            for unit in task.get('payload', {}).get('load_units', [])))

    @staticmethod
    def _targets(task: Mapping[str, Any]) -> dict[tuple, tuple[str, str, str]]:
        """Target key -> (rule_id, rule_phase, checkpoint), without inventing checks."""
        targets = {}

        def nav(goal: Mapping[str, Any], name: str, checkpoint: str) -> None:
            targets[('navigation_goal', name)] = (
                goal['navigation_verification_rule_id'], 'completion', checkpoint)

        family = task['task_type']
        if family == 'navigation':
            nav(task['goal_pose'], 'goal', 'navigation_arrival')
        elif family == 'inspection':
            if task['acquisition']['mode'] == 'at_robot_goal':
                nav(task['acquisition']['robot_goal_pose'], 'goal', 'inspection_arrival')
            for request in (task['acquisition'].get('sensor_requests', []) +
                            task.get('analysis_requests', [])):
                targets[('inspection_request', request['request_id'])] = (
                    request['verification_rule_id'], 'completion', 'inspection:' + request['request_id'])
        elif family == 'lifting':
            checkpoints = {'pre_lift': 'before_hoisting', 'attachment': 'before_hoisting',
                           'transfer': 'before_placement', 'placement': 'task_completion',
                           'release': 'task_completion'}
            for unit in task['payload']['load_units']:
                for phase, checkpoint in checkpoints.items():
                    targets[('lifting_phase', unit['load_unit_id'], phase)] = (
                        unit['verification_rule_id'], phase, checkpoint)
        elif family == 'transport':
            nav(task['source']['arrival_pose'], 'source', 'source_arrival')
            nav(task['destination']['arrival_pose'], 'destination', 'destination_arrival')
            for unit in task['payload']['load_units']:
                for phase in ('loading', 'delivery'):
                    targets[('load_unit', unit['load_unit_id'], phase)] = (
                        unit['verification_rule_id'], phase, phase + ':' + unit['load_unit_id'])
        return targets

    @staticmethod
    def _gate_name(checkpoint: str) -> str:
        if checkpoint in ('before_hoisting', 'before_placement'):
            return checkpoint
        if checkpoint == 'source_arrival':
            return 'before_loading'
        if checkpoint.startswith('loading:'):
            return 'loaded_travel'
        if checkpoint == 'destination_arrival':
            return 'before_unloading'
        return 'task_completion'

    def check(self, policy: Mapping[str, Any], task: Mapping[str, Any], *,
              rules: Mapping[str, Mapping[str, Any]] | None = None) -> ValidationReport:
        report = self.schemas.check(policy, 'verification_policy.schema.json')
        report.extend(self.schemas.check(task, 'task.schema.json'))
        if not report.valid:
            return report
        def error(code: str, message: str) -> None:
            report.add('consistency', Severity.ERROR.value, code, message, blocking=True)

        reference = task.get('verification_policy_ref')
        if not reference or (reference.get('policy_id'), reference.get('policy_revision')) != (
                policy['policy_id'], policy['policy_revision']):
            error('POLICY.REFERENCE', 'Task must reference the exact policy ID and revision')
        if rules is None:
            report.add('consistency', Severity.UNKNOWN.value, 'POLICY.RULES_UNCHECKED',
                       'Verification rules required to validate policy coverage', blocking=True)
            return report
        if not isinstance(rules, Mapping):
            error('POLICY.RULES_INVALID', 'Verification rules must be an ID-indexed mapping')
            return report
        if task['task_type'] in ('transport', 'lifting'):
            unit_ids = [unit['load_unit_id'] for unit in task['payload']['load_units']]
            if len(unit_ids) != len(set(unit_ids)):
                error('POLICY.DUPLICATE_LOAD_UNIT', 'Transport load_unit_id values must be unique')
        if task['task_type'] == 'inspection':
            request_ids = [req['request_id'] for req in (task['acquisition'].get('sensor_requests', []) +
                           task.get('analysis_requests', []))]
            if len(request_ids) != len(set(request_ids)):
                error('POLICY.DUPLICATE_INSPECTION_REQUEST', 'Inspection request IDs must be unique')
        targets = self._targets(task)
        expected = {}
        for key, (rid, phase, checkpoint) in targets.items():
            rule = rules.get(rid)
            if rule is None:
                error('POLICY.RULE_MISSING', f'Rule {rid} / {phase} unavailable')
                continue
            rule_report = self.schemas.check(rule, 'verification_rule.schema.json')
            report.extend(rule_report)
            if not rule_report.valid:
                continue
            rule_type = ('navigation' if key[0] == 'navigation_goal' else
                         'inspection' if key[0] == 'inspection_request' else
                         'lifting' if key[0] == 'lifting_phase' else 'transport')
            if rule['verification_rule_id'] != rid or rule['task_type'] != rule_type:
                error('POLICY.RULE_MISMATCH', f'Rule {rid} does not match its ID or {rule_type} task family')
                continue
            if phase not in rule:
                error('POLICY.RULE_MISSING', f'Rule {rid} / {phase} unavailable')
                continue
            for check_id in enabled_rules(dict(rule)).get(phase, {}):
                expected[key + (check_id,)] = checkpoint
        requirements = {}
        seen_targets = set()
        for req in policy['requirements']:
            rid = req['requirement_id']
            if rid in requirements:
                error('POLICY.DUPLICATE_REQUIREMENT', f'Duplicate requirement {rid}')
            requirements[rid] = req
            target = req['target']
            kind = target['kind']
            key = ((kind, target['goal']) if kind == 'navigation_goal' else
                   (kind, target['request_id']) if kind == 'inspection_request' else
                   (kind, target['load_unit_id'], target['phase'])) + (target['check_id'],)
            if key in seen_targets:
                error('POLICY.DUPLICATE_TARGET', f'Repeated check target {key}')
            seen_targets.add(key)
            checkpoint = expected.get(key)
            if checkpoint is None:
                error('POLICY.INVALID_TARGET', f'Unknown/disabled check target {key}')
            if checkpoint is not None:
                external = ({'source_arrival': 'after_source_arrival',
                             'destination_arrival': 'after_destination_arrival',
                             'navigation_arrival': 'after_navigation_arrival',
                             'inspection_arrival': 'after_inspection_arrival'}.get(checkpoint,
                             'after_loading' if checkpoint.startswith('loading:') else
                             'after_unloading' if checkpoint.startswith('delivery:') else checkpoint))
                if req['checkpoint'] != external:
                    error('POLICY.CHECKPOINT', f'{rid}: incorrect checkpoint')
            level = req['handling']['level']
            check = target['check_id']
            if level == 'advisory' and self.is_protected(task, target):
                error('POLICY.PROTECTED_ADVISORY', f'{rid}: {check} cannot be advisory')
            if check in BLOCKING_CHECKS and level != 'blocking':
                error('POLICY.BLOCKING_FLOOR', f'{rid}: {check} must be blocking')
        if seen_targets != set(expected):
            error('POLICY.COVERAGE', f'Policy must cover every enabled check; missing={sorted(set(expected)-seen_targets)}, extra={sorted(seen_targets-set(expected))}')
        for rid, req in requirements.items():
            for dep in req['depends_on']:
                if dep == rid or dep not in requirements:
                    error('POLICY.DEPENDENCY', f'{rid}: missing/self dependency {dep}')
                elif req['checkpoint'] != requirements[dep]['checkpoint']:
                    error('POLICY.DEPENDENCY_CHECKPOINT', f'{rid}: dependency {dep} belongs to another checkpoint')
        visited, visiting = set(), set()

        def walk(rid: str) -> None:
            if rid in visiting:
                error('POLICY.DEPENDENCY_CYCLE', f'Cycle at {rid}')
                return
            if rid in visited:
                return
            visiting.add(rid)
            for dep in requirements[rid]['depends_on']:
                if dep in requirements and dep not in visiting:
                    walk(dep)
                elif dep in visiting:
                    error('POLICY.DEPENDENCY_CYCLE', f'Cycle at {dep}')
            visiting.remove(rid)
            visited.add(rid)

        for rid in requirements:
            walk(rid)
        gates = {}
        for gate in policy['gates']:
            name = gate['gate']
            if name in gates:
                error('POLICY.DUPLICATE_GATE', f'Duplicate gate {name}')
            gates[name] = gate
            for rid in gate['requirements']:
                if rid not in requirements:
                    error('POLICY.GATE_REFERENCE', f'{name}: unknown requirement {rid}')
                elif self._gate_name(expected.get(self._target_key(requirements[rid]), '')) != name:
                    error('POLICY.GATE_CHECKPOINT', f'{name}: wrong requirement checkpoint {rid}')
        for rid, req in requirements.items():
            checkpoint = expected.get(self._target_key(req))
            if checkpoint is None:
                continue
            gate_name = self._gate_name(checkpoint)
            if rid not in gates.get(gate_name, {}).get('requirements', []):
                error('POLICY.GATE_COVERAGE', f'{rid} missing from {gate_name}')
        if task['task_type'] == 'lifting':
            mandatory = {'pre_lift': {'load_identity', 'mass_and_capacity_compatible'},
                         'attachment': {'rigging_confirmed'},
                         'transfer': {'transfer_within_limits'},
                         'placement': {'load_at_destination'},
                         'release': {'load_supported_and_released'}}
            for unit in task['payload']['load_units']:
                rule = rules.get(unit['verification_rule_id'], {})
                for phase, required in mandatory.items():
                    available = set(enabled_rules(dict(rule)).get(phase, {})) if phase in rule else set()
                    if not required <= available:
                        error('POLICY.LIFTING_SAFETY_FLOOR',
                              f'{unit["load_unit_id"]}/{phase}: mandatory lifting checks disabled/missing')
            for requirement in policy['requirements']:
                if requirement['handling']['level'] != 'blocking':
                    error('POLICY.LIFTING_BLOCKING', 'All lifting gates must be blocking')
        if task['task_type'] == 'transport':
            for endpoint in ('source', 'destination'):
                rule_id = task[endpoint]['arrival_pose']['navigation_verification_rule_id']
                nav_rule = rules.get(rule_id, {})
                arrival_checks = (enabled_rules(dict(nav_rule)).get('completion', {})
                                  if 'completion' in nav_rule else {})
                if not {'robot_stopped', 'goal_position'} <= set(arrival_checks):
                    error('POLICY.STOPPED_ARRIVAL',
                          f'{endpoint}: enabled arrival-position and stopped-state checks required')
            for unit in task['payload']['load_units']:
                uid = unit['load_unit_id']
                unit_rule = rules.get(unit['verification_rule_id'], {})
                loading = enabled_rules(dict(unit_rule)).get('loading', {}) if 'loading' in unit_rule else {}
                if not {'payload_presence', 'payload_type', 'payload_secured'} <= set(loading):
                    error('POLICY.TRANSPORT_SAFETY_FLOOR',
                          f'{uid}: enabled presence, identity and retention checks are mandatory')
                delivery = [r for r in policy['requirements'] if r['target']['kind'] == 'load_unit'
                            and r['target']['load_unit_id'] == uid
                            and r['target']['phase'] == 'delivery'
                            and r['target']['check_id'] in ('payload_at_destination', 'destination_handover')]
                if not delivery:
                    error('POLICY.DELIVERY_PROOF', f'{uid}: no positive destination proof in rule/policy')
        return report

    @staticmethod
    def _target_key(req: Mapping[str, Any]) -> tuple:
        t = req['target']
        return ((t['kind'], t['goal']) if t['kind'] == 'navigation_goal' else
                (t['kind'], t['request_id']) if t['kind'] == 'inspection_request' else
                (t['kind'], t['load_unit_id'], t['phase'])) + (t['check_id'],)
