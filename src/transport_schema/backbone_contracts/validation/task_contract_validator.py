"""Offline cross-file task checks; structural validity is not runtime admission.

Use supplied documents only. A task contract never turns unknown hardware,
map registration, retention, or pose freshness into verified properties.
"""
from __future__ import annotations

from typing import Any, Mapping

from ..resolution.providers.verification import provider_candidates, TASK_CAPABILITY
from ..types.enums import Severity
from .result import ValidationReport
from .schema_validator import SchemaValidator


class TaskContractValidator:
    """Check static task references against supplied authoritative declarations."""

    def __init__(self, schemas: SchemaValidator | None = None):
        self.schemas = schemas or SchemaValidator()

    def check(self, task: Mapping[str, Any], *, profile: Mapping[str, Any] | None = None,
              capabilities: Mapping[str, Any] | None = None,
              zones: Mapping[str, Any] | None = None,
              resources: Mapping[str, Mapping[str, Any]] | None = None,
              registrations: Mapping[str, Mapping[str, Any]] | None = None,
              rules: Mapping[str, Mapping[str, Any]] | None = None,
              issue_policies: Mapping[str, Any] | None = None,
              operating_context: Mapping[str, Any] | None = None,
              verification_policy: Mapping[str, Any] | None = None,
              verification_policies: Mapping[tuple[str, int], Mapping[str, Any]] | None = None,
              verified_frames: frozenset[str] = frozenset(),
              verified_zone_presence: frozenset[str] = frozenset(),
              authorized_transit_zones: frozenset[str] = frozenset(),
              children: list[Mapping[str, Any]] | None = None) -> ValidationReport:
        report = self.schemas.check(task, 'task.schema.json')
        if not report.valid:
            return report

        def problem(code: str, message: str, *, unknown: bool = False) -> None:
            report.add('consistency', Severity.UNKNOWN.value if unknown else Severity.ERROR.value,
                       code, message, blocking=not unknown)

        targets = task.get('targets', [])
        target_ids = [item['target_id'] for item in targets if 'target_id' in item]
        if len(target_ids) != len(set(target_ids)):
            problem('TASK.DUPLICATE_TARGET_ID', 'Target aliases must be unique within one task')
        element_refs = [(item['element_ref']['model_ref'], item['element_ref']['revision_ref'],
                         item['element_ref']['global_id']) for item in targets]
        if len(element_refs) != len(set(element_refs)):
            problem('TASK.DUPLICATE_TARGET_ELEMENT',
                    'Repeated IFC element identity in targets; use a unique target reference')
        if targets:
            problem('TASK.IFC_TARGETS_UNRESOLVED',
                    'IFC target identities/types require an authoritative model-revision resolver; '
                    'the declared references alone do not verify existence or geometry', unknown=True)
        task_type = task['task_type']
        if (task_type != 'composite' and verification_policy is None and
                verification_policies is not None):
            ref = task['verification_policy_ref']
            verification_policy = verification_policies.get(
                (ref['policy_id'], ref['policy_revision']))
        if task_type in ('transport', 'lifting'):
            unit_ids = [unit['load_unit_id'] for unit in task['payload']['load_units']]
            if len(unit_ids) != len(set(unit_ids)):
                problem('TASK.DUPLICATE_LOAD_UNIT', 'Task load_unit_id values must be unique')
        elif task_type == 'inspection':
            requests = (task['acquisition'].get('sensor_requests', []) +
                        task.get('analysis_requests', []))
            request_ids = [request['request_id'] for request in requests]
            if len(request_ids) != len(set(request_ids)):
                problem('TASK.DUPLICATE_INSPECTION_REQUEST', 'Inspection request IDs must be unique')
        if task_type == 'composite':
            from .composite_task_validator import CompositeTaskValidator
            # A composite has no direct robot movement or zone goal. It owns
            # immutable child references, not child feedback or motor commands.
            report.extend(CompositeTaskValidator(self.schemas).check(task, children=children))
            if issue_policies is not None:
                report.extend(self.schemas.check(issue_policies, 'issue_policies.schema.json'))
                if issue_policies.get('policy_set_id') != task['issue_policy_set_id']:
                    problem('TASK.ISSUE_POLICY_ID', 'Parent issue-policy identity mismatch')
            else:
                problem('TASK.ISSUE_POLICY_MISSING', 'Parent issue policy not supplied', unknown=True)
            if profile is not None:
                report.extend(self.schemas.check(profile, 'robot_profile.schema.json'))
                if profile.get('robot_id') != task['robot_id']:
                    problem('TASK.ROBOT', 'Parent robot_id differs from profile')
            else:
                problem('TASK.PROFILE_REQUIRED', 'Profile not supplied', unknown=True)
            if operating_context is not None:
                report.extend(self.schemas.check(operating_context, 'robot_operating_context.schema.json'))
                if operating_context.get('robot_id') != task['robot_id']:
                    problem('TASK.CONTEXT_ROBOT', 'Parent operating context robot mismatch')
                if profile is not None and operating_context.get('profile_revision') != profile.get('profile_revision'):
                    problem('TASK.CONTEXT_PROFILE', 'Parent operating-context profile revision mismatch')
            else:
                problem('TASK.CONTEXT_MISSING', 'Operating context not supplied', unknown=True)
            if report.valid and children is not None:
                # Validate each referenced direct child through the original
                # task validator, including its zone, sensor and rule checks.
                indexed = {(c.get('task_id'), c.get('task_revision')): c for c in children}
                checked: set[tuple[str, int]] = set()
                for step in task['steps']:
                    ref = step['task_ref']
                    key = (ref['task_id'], ref['task_revision'])
                    if key in checked or key not in indexed:
                        continue
                    checked.add(key)
                    child = indexed[key]
                    child_report = self.check(
                        child, profile=profile, capabilities=capabilities, zones=zones,
                        resources=resources, rules=rules, issue_policies=issue_policies,
                        operating_context=operating_context, verification_policy=None,
                        verification_policies=verification_policies,
                        verified_frames=verified_frames, verified_zone_presence=verified_zone_presence,
                        authorized_transit_zones=authorized_transit_zones,
                        children=children if child.get('task_type') == 'composite' else None)
                    for finding in child_report.findings:
                        report.add(finding.stage, finding.severity, finding.code,
                                   f"step {step['step_id']}: {finding.message}",
                                   path=finding.path, blocking=finding.blocking)
            return report
        # Structurally validate every supplied companion before resolving references.
        for document, schema in ((profile, 'robot_profile.schema.json'),
                                 (capabilities, 'capabilities.schema.json'),
                                 (operating_context, 'robot_operating_context.schema.json'),
                                 (zones, 'semantic_zones.schema.json')):
            if document is not None:
                report.extend(self.schemas.check(document, schema))
        for resource in (resources or {}).values():
            report.extend(self.schemas.check(resource, 'environment_resource.schema.json'))
        if not report.valid:
            return report
        if profile is not None and capabilities is not None:
            from .robot_profile_validator import RobotProfileValidator
            report.extend(RobotProfileValidator().check(profile, capabilities=capabilities))
        if profile is not None:
            if profile.get('robot_id') != task['robot_id']:
                problem('TASK.ROBOT', 'Task robot_id differs from profile robot_id')
        else:
            problem('TASK.PROFILE_REQUIRED', 'Robot profile not supplied; hardware unknown', unknown=True)
        if capabilities is not None:
            if capabilities.get('robot_id') != task['robot_id']:
                problem('TASK.CAPABILITIES_ROBOT', 'Capabilities robot_id differs from task')
            if profile is not None and capabilities.get('profile_revision') != profile.get('profile_revision'):
                problem('TASK.PROFILE_REVISION', 'Capabilities reference a different profile revision')
            name = TASK_CAPABILITY.get(task_type)
            if name not in capabilities.get('capability_profiles', {}):
                problem('TASK.CAPABILITY', 'Missing declared capability ' + str(name))
        else:
            problem('TASK.CAPABILITIES_REQUIRED', 'Capabilities not supplied', unknown=True)
        if zones is None:
            problem('TASK.ZONES_REQUIRED', 'Semantic zones not supplied', unknown=True)
        else:
            all_zones = zones.get('zones', {})
            requests = []
            if task_type == 'navigation':
                requests.append((task.get('goal_zone_ref'), 'transit'))
            elif task_type == 'transport':
                requests.extend(((task['source']['zone_ref'], 'loading'),
                                 (task['destination']['zone_ref'], 'unloading')))
            elif task_type == 'lifting':
                requests.extend(((task['source']['zone_ref'], 'loading'),
                                 (task['destination']['zone_ref'], 'unloading')))
            elif task_type == 'inspection' and task.get('target_zone_ref'):
                requests.append((task['target_zone_ref'], 'inspection'))
            for zone_ref, operation in requests:
                if zone_ref not in all_zones:
                    problem('TASK.ZONE_UNKNOWN', f'Unknown {operation} zone {zone_ref}')
                    continue
                zone = all_zones[zone_ref]
                if operation != 'transit' and operation not in zone.get('allowed_operations', []):
                    problem('TASK.ZONE_OPERATION', f'{zone_ref} does not permit {operation}')
                if operation == 'transit' and zone_ref not in authorized_transit_zones:
                    # allowed_operations describes operations, not transit permission.
                    problem('TASK.TRANSIT_UNVERIFIED', f'{zone_ref} transit authorization not established', unknown=True)
                if task_type == 'inspection' and task['acquisition']['mode'] == 'at_current_pose':
                    if zone_ref not in verified_zone_presence:
                        problem('TASK.ZONE_PRESENCE_UNVERIFIED',
                                f'{zone_ref}: current robot presence not independently verified', unknown=True)
                elif not resources:
                    problem('TASK.MAP_UNVERIFIED', f'{zone_ref}: map assets not supplied', unknown=True)
        # A registration is a coordinate conversion, not authorization to switch maps.
        if zones is not None and task_type == 'transport':
            src = zones.get('zones', {}).get(task['source']['zone_ref'])
            dst = zones.get('zones', {}).get(task['destination']['zone_ref'])
            if src is not None and dst is not None:
                src_ref, dst_ref = src['geometry_resource_ref'], dst['geometry_resource_ref']
                if src_ref['resource_type'] == dst_ref['resource_type'] == 'environment_resource':
                    if (src_ref['resource_id'], src_ref['resource_revision'], src_ref['asset_id']) != (                            dst_ref['resource_id'], dst_ref['resource_revision'], dst_ref['asset_id']):
                        problem('TASK.CROSS_MAP_TRANSITION_UNSUPPORTED',
                                'Source and destination require distinct navigation-map assets; '
                                'automatic map transitions are not supported')
                elif src_ref != dst_ref:
                    problem('TASK.MAP_SELECTION_UNRESOLVED',
                            'Transport zone geometry does not resolve to one navigation map', unknown=True)
        if zones is not None:
            for zone_ref, _ in requests:
                zone = zones.get('zones', {}).get(zone_ref)
                if zone is not None and zone['geometry_resource_ref']['resource_type'] == 'bim_model':
                    problem('TASK.BIM_REGISTRATION_UNVERIFIED',
                            f'{zone_ref}: BIM coordinates require externally verified map registration', unknown=True)
        goals = ([task['goal_pose']] if task_type == 'navigation' else
                 [task['source']['arrival_pose'], task['destination']['arrival_pose']]
                 if task_type == 'transport' else
                 [task['acquisition']['robot_goal_pose']]
                 if task_type == 'inspection' and task['acquisition']['mode'] == 'at_robot_goal'
                 else [task['lifting']['motion_target']['pose']]
                 if task_type == 'lifting' and task['lifting']['motion_target']['target_type'].startswith('cartesian_')
                 else [])
        if zones is not None:
            zone_ids = ([task.get('goal_zone_ref')] if task_type == 'navigation' else
                        [task['source']['zone_ref'], task['destination']['zone_ref']]
                        if task_type == 'transport' else
                        [task['destination']['zone_ref']] if task_type == 'lifting' else
                        [task.get('target_zone_ref')])
            relevant = [zones.get('zones', {}).get(zone_id) if zone_id else None for zone_id in zone_ids]
            for goal, zone in zip(goals, relevant):
                if zone is not None and zone['geometry_resource_ref']['resource_type'] == 'environment_resource':
                    if goal['frame_id'] != zone['geometry_resource_ref']['frame_id']:
                        problem('TASK.GOAL_FRAME_MISMATCH',
                                f"Goal frame {goal['frame_id']} differs from zone map frame "
                                f"{zone['geometry_resource_ref']['frame_id']}")
        for goal in goals:
            if goal['frame_id'] not in verified_frames:
                problem('TASK.MAP_REGISTRATION',
                        f"Frame {goal['frame_id']}: no trusted map/TF registration attestation", unknown=True)
        if task_type == 'inspection':
            if profile is not None:
                sensors = {s['sensor_id'] for s in profile.get('sensors', [])}
                for request in task['acquisition'].get('sensor_requests', []):
                    if request['sensor_ref'] not in sensors:
                        problem('TASK.INSPECTION_SENSOR', f"Unknown requested sensor {request['sensor_ref']}")
            if capabilities is not None:
                inspection = capabilities.get('capability_profiles', {}).get('inspection')
                sources = {s['source_id']: s for s in inspection['data_sources']} if inspection else {}
                for request in task['acquisition'].get('sensor_requests', []):
                    if not any(s['source_type'] == 'sensor' and
                               s['sensor_refs'] == [request['sensor_ref']] and
                               request['data_type'] in s['output_types'] for s in sources.values()):
                        problem('TASK.INSPECTION_DATA_SOURCE',
                                f"No sensor source supports {request['sensor_ref']} / {request['data_type']}")
                for request in task.get('analysis_requests', []):
                    source = sources.get(request['source_ref'])
                    if source is None or source['source_type'] != 'processing':
                        problem('TASK.INSPECTION_PROCESSING_SOURCE',
                                f"Unknown processing source {request['source_ref']}")
                    elif 'question' in request and source['method'] != 'vlm':
                        problem('TASK.INSPECTION_QUESTION_UNSUPPORTED',
                                f"{request['source_ref']} does not declare VLM question answering")
            elif task.get('analysis_requests'):
                problem('TASK.INSPECTION_CAPABILITIES_UNCHECKED',
                        'Processing source references require the robot capabilities', unknown=True)
        if operating_context is not None:
            if operating_context.get('robot_id') != task['robot_id']:
                problem('TASK.CONTEXT_ROBOT', 'Operating-context robot identity mismatch')
            if profile is not None and operating_context.get('profile_revision') != profile.get('profile_revision'):
                problem('TASK.CONTEXT_PROFILE', 'Operating context refers to another profile revision')
            requested_zones = ([task.get('goal_zone_ref')] if task_type == 'navigation' else
                               [task['source']['zone_ref'], task['destination']['zone_ref']] if task_type in ('transport', 'lifting') else
                               [task.get('target_zone_ref')])
            permitted_zones = set(operating_context.get('authorized_zone_refs', []))
            for zone_id in requested_zones:
                if zone_id and zone_id not in permitted_zones:
                    problem('TASK.CONTEXT_ZONE', f'Zone {zone_id} not authorized by operating context')
        else:
            problem('TASK.CONTEXT_MISSING', 'Revisioned robot operating context not supplied', unknown=True)
        if zones is not None and resources is not None:
            from .semantic_environment_validator import SemanticEnvironmentValidator
            report.extend(SemanticEnvironmentValidator().check(zones, resources, registrations=registrations))
        if task_type == 'transport':
            payload = task['payload']
            carrier = payload['carrier_ref']
            if profile is not None:
                attachment = profile.get('attachments', {}).get(carrier)
                if attachment is None:
                    problem('TASK.CARRIER_UNKNOWN', f'Carrier {carrier} not declared on robot')
                else:
                    limit = attachment.get('carrier_properties', {}).get('payload_limits', {}).get('max_total_payload_mass_kg')
                    if limit is None:
                        problem('TASK.PAYLOAD_LIMIT_UNKNOWN',
                                f'Carrier {carrier}: declared maximum payload mass unknown', unknown=True)
                    elif payload.get('total_mass_kg') is not None and payload['total_mass_kg'] > limit:
                        problem('TASK.PAYLOAD_CAPACITY_EXCEEDED',
                                f"Payload mass {payload['total_mass_kg']} kg exceeds carrier {carrier} "
                                f'declared limit {limit} kg')
            if payload.get('total_mass_kg') is None:
                problem('TASK.PAYLOAD_MASS', 'Payload total mass unknown; transport admission blocked', unknown=True)
            for unit in payload['load_units']:
                if not unit.get('verification_rule_id'):
                    problem('TASK.UNIT_RULE', 'Load unit missing verification rule')
            if not task.get('destination_receipt_required'):
                problem('TASK.DELIVERY_RECEIPT', 'Transport must require destination-linked receipt', unknown=True)
        if task_type == 'lifting':
            lifting = task['lifting']
            payload = task['payload']
            mode = lifting['motion_target']['target_type']
            if not task.get('destination_receipt_required'):
                problem('TASK.LIFT_RECEIPT', 'Lifting requires destination receipt')
            if payload.get('total_mass_kg') is None or payload['total_mass_kg'] <= 0:
                problem('TASK.LIFT_MASS_UNKNOWN', 'Trusted positive suspended mass required', unknown=True)
            crane = profile.get('subsystems', {}).get('crane') if profile else None
            hook = profile.get('attachments', {}).get(lifting['lifting_interface_ref']) if profile else None
            if profile is not None:
                if not crane or crane['crane_id'] != lifting['crane_ref']:
                    problem('TASK.CRANE_REF', 'Lifting crane subsystem not declared')
                if (not hook or hook.get('type') != 'lifting_hook' or not crane or
                        hook['mount']['parent_ref'] != crane['crane_id']):
                    problem('TASK.HOOK_REF', 'Lifting interface not mounted on declared crane')
            capability = (capabilities.get('capability_profiles', {}).get('lifting')
                          if capabilities else None)
            if capability:
                if mode not in capability['supported_motion_modes']:
                    problem('TASK.LIFT_GOAL_MODE', f'Crane does not declare {mode} motion-target support')
                if task['load_handling_mode'] not in capability['load_handling_modes']:
                    problem('TASK.LIFT_HANDLING_MODE', 'Load handling mode not supported')
                if (capability['crane_ref'] != lifting['crane_ref'] or
                        capability['lifting_interface_ref'] != lifting['lifting_interface_ref']):
                    problem('TASK.LIFT_CAPABILITY_REF', 'Lifting capability references differ')
            if crane:
                limits = [crane['lifting_limits']['max_total_suspended_mass_kg']]
                if hook:
                    limits.append(hook['payload_limits']['max_suspended_mass_kg'])
                if capability:
                    limits.append(capability['max_suspended_mass_kg'])
                if any(value is None for value in limits):
                    problem('TASK.LIFT_CAPACITY_UNKNOWN', 'Lifting capacity not verified', unknown=True)
                elif payload.get('total_mass_kg') is not None and any(
                        payload['total_mass_kg'] > value for value in limits):
                    problem('TASK.LIFT_OVER_CAPACITY', 'Suspended mass exceeds a declared lifting limit')
                targets = (lifting['motion_target'].get('joints') or
                           ([lifting['motion_target']['joint']] if 'joint' in lifting['motion_target'] else []))
                declared = {joint['joint_name']: joint for joint in crane['joint_definitions']}
                names = [joint['joint_name'] for joint in targets]
                if len(names) != len(set(names)):
                    problem('TASK.LIFT_DUPLICATE_JOINT', 'Joint goal repeats a joint')
                for joint in targets:
                    configured = declared.get(joint['joint_name'])
                    if not configured or configured['actuation'] != 'ACTUATED':
                        problem('TASK.LIFT_JOINT', f'Joint {joint["joint_name"]} is not an actuated crane axis')
                    elif joint['position_unit'] != configured['position_unit']:
                        problem('TASK.LIFT_JOINT_UNIT', f'Joint {joint["joint_name"]} unit mismatch')
                    elif configured.get('command_interface') != 'position':
                        problem('TASK.LIFT_JOINT_INTERFACE', 'Joint does not declare position control')
            if 'motion_constraints' not in lifting or any(
                    value is None for value in lifting['motion_constraints'].values()):
                problem('TASK.LIFT_CONSTRAINTS_UNKNOWN', 'Lifting motion constraints require review', unknown=True)
        if issue_policies is None:
            problem('TASK.ISSUE_POLICY_MISSING', 'Issue policy document not supplied', unknown=True)
        else:
            report.extend(self.schemas.check(issue_policies, 'issue_policies.schema.json'))
            if issue_policies.get('policy_set_id') != task['issue_policy_set_id']:
                problem('TASK.ISSUE_POLICY_ID', 'Task issue-policy reference mismatch')
        if verification_policy is None:
            problem('TASK.VERIFICATION_POLICY_MISSING',
                    'Referenced verification policy not supplied', unknown=True)
        else:
            from .verification_policy_validator import VerificationPolicyValidator
            report.extend(VerificationPolicyValidator(self.schemas).check(
                verification_policy, task, rules=rules))
        if rules is not None:
            for rule_id, rule_type in referenced_rules(task):
                rule = rules.get(rule_id)
                if rule is None:
                    problem('TASK.RULE_MISSING', f'Referenced {rule_type} rule not supplied: {rule_id}')
                    continue
                report.extend(self.schemas.check(rule, 'verification_rule.schema.json'))
                if rule.get('verification_rule_id') != rule_id or rule.get('task_type') != rule_type:
                    problem('TASK.RULE_MISMATCH', f'Rule identity/type mismatch: {rule_id}')
                if capabilities is not None:
                    cap_profiles = capabilities.get('capability_profiles', {})
                    for phase in ('completion', 'loading', 'delivery', 'pre_lift', 'attachment',
                                  'transfer', 'placement', 'release'):
                        for check, config in rule.get(phase, {}).get('rules', {}).items():
                            if config.get('enabled') and not provider_candidates(cap_profiles, TASK_CAPABILITY[rule_type], check):
                                problem('TASK.EVIDENCE_PROVIDER_MISSING',
                                        f'{rule_id}.{phase}.{check}: no declared evidence provider', unknown=True)
        else:
            problem('TASK.RULES_UNCHECKED', 'Verification-rule references not resolved', unknown=True)
        return report


def referenced_rules(task: Mapping[str, Any]) -> list[tuple[str, str]]:
    """Return exact referenced rule IDs, without substituting a default rule."""
    kind = task['task_type']
    result: list[tuple[str, str]] = []
    if kind == 'navigation':
        result.append((task['goal_pose']['navigation_verification_rule_id'], 'navigation'))
    elif kind == 'transport':
        for endpoint in ('source', 'destination'):
            result.append((task[endpoint]['arrival_pose']['navigation_verification_rule_id'], 'navigation'))
        for unit in task['payload']['load_units']:
            result.append((unit['verification_rule_id'], 'transport'))
    elif kind == 'lifting':
        for unit in task['payload']['load_units']:
            result.append((unit['verification_rule_id'], 'lifting'))
    elif kind == 'inspection':
        for request in (task['acquisition'].get('sensor_requests', []) +
                        task.get('analysis_requests', [])):
            result.append((request['verification_rule_id'], 'inspection'))
        if task['acquisition']['mode'] == 'at_robot_goal':
            result.append((task['acquisition']['robot_goal_pose']['navigation_verification_rule_id'], 'navigation'))
    return list(dict.fromkeys(result))
