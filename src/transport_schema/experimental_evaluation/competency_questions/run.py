"""Assess fixture-backed competency questions without changing production contracts.

These application-oriented questions assess answerability from declared documents.
They do not establish ontological completeness, physical accuracy, or runtime admission.
"""
from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any

from backbone_contracts.storage.json_codec import strict_json_loads
from backbone_contracts.validation.robot_profile_validator import RobotProfileValidator
from backbone_contracts.validation.schema_validator import SchemaValidator


ROOT = Path(__file__).resolve().parents[2]
QUESTIONS = Path(__file__).resolve().parent / 'questions.json'
SCHEMAS = SchemaValidator()
PROFILES = RobotProfileValidator(schema_validator=SCHEMAS)


def _read_document(relative_path: str) -> dict[str, Any]:
    """Read only JSON fixtures inside the bundled contract package."""
    if not isinstance(relative_path, str):
        raise ValueError('Document path must be a string')
    path = (ROOT / relative_path).resolve()
    if not path.is_relative_to(ROOT) or path.suffix != '.json' or not path.is_file():
        raise ValueError(f'Invalid fixture path: {relative_path}')
    document = strict_json_loads(path.read_text(encoding='utf-8'))
    if not isinstance(document, dict):
        raise ValueError(f'Expected JSON object: {relative_path}')
    return document


def load_questions() -> list[dict[str, Any]]:
    """Load predeclared competency questions and expected answers."""
    questions = json.loads(QUESTIONS.read_text(encoding='utf-8'),
                           parse_constant=lambda value: (_ for _ in ()).throw(
                               ValueError(f'Invalid JSON constant: {value}')))
    if not isinstance(questions, list) or not questions:
        raise ValueError('Expected nonempty competency-question catalog')
    ids = [item['id'] for item in questions]
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate competency-question IDs')
    return questions


def _require_schema(document: dict[str, Any], schema: str) -> None:
    report = SCHEMAS.check(document, schema)
    if not report.valid:
        details = ', '.join(item.code for item in report.findings)
        raise ValueError(f'{schema} validation failed: {details}')


def _answer_robot_composition(documents: list[dict[str, Any]]) -> dict[str, Any]:
    answer = {}
    for profile in documents:
        report = PROFILES.check(profile)
        if not report.valid:
            raise ValueError('Robot Profile failed structural/local validation')
        answer[profile['robot_id']] = sorted(profile['subsystems'])
    return answer


def _answer_navigation_dependencies(documents: list[dict[str, Any]]) -> dict[str, Any]:
    profile, capabilities = documents
    report = PROFILES.check(profile, capabilities=capabilities)
    if not report.valid:
        raise ValueError('Robot Profile and Capabilities failed cross-checks')
    navigation = capabilities['capability_profiles']['navigation']
    declared_sensors = {sensor['sensor_id'] for sensor in profile['sensors']}
    bound_sensors = sorted(binding['sensor_ref'] for binding in navigation['sensor_bindings'])
    requires = sorted(navigation['requires_capabilities'])
    return {
        'robot_id': profile['robot_id'],
        'capability': 'navigation',
        'requires_capabilities': requires,
        'bound_sensor_ids': bound_sensors,
        'bindings_declared_in_profile': all(sensor in declared_sensors for sensor in bound_sensors),
        'referenced_capabilities_present': all(
            item in capabilities['capability_profiles'] for item in requires),
        'profile_revision_matches': (
            profile['profile_revision'] == capabilities['profile_revision']),
    }


def _answer_navigation_spatial_reference(documents: list[dict[str, Any]]) -> dict[str, Any]:
    task, zones, resource = documents
    _require_schema(task, 'task.schema.json')
    _require_schema(zones, 'semantic_zones.schema.json')
    _require_schema(resource, 'environment_resource.schema.json')
    zone_ref = task['goal_zone_ref']
    zone = zones['zones'].get(zone_ref)
    if zone is None:
        raise ValueError(f'Unknown zone: {zone_ref}')
    registration = zone['geometry_resource_ref']
    asset = resource['assets'].get(registration['asset_id'])
    if asset is None:
        raise ValueError(f'Unknown asset: {registration["asset_id"]}')
    frame_id = task['goal_pose']['frame_id']
    refs_match = (registration['resource_type'] == 'environment_resource' and
                  registration['resource_id'] == resource['environment_id'] and
                  registration['resource_revision'] == resource['revision'] and
                  registration['frame_id'] == zone['geometry_frame_id'] == asset['frame_id'] == frame_id)
    return {
        'task_id': task['task_id'],
        'zone_ref': zone_ref,
        'resource_id': registration['resource_id'],
        'resource_revision': registration['resource_revision'],
        'asset_id': registration['asset_id'],
        'frame_id': frame_id,
        'declared_references_match': refs_match,
        # A matching frame string does NOT verify an external transform or map registration.
        'registration_verified': False,
    }


def _answer_task_specialization(documents: list[dict[str, Any]]) -> dict[str, Any]:
    required = {
        'navigation': ('goal_pose', 'goal_zone_ref'),
        'inspection': ('acquisition', 'analysis_requests', 'target_zone_ref'),
        'transport': ('destination', 'payload', 'source'),
    }
    answer = {}
    for task in documents:
        _require_schema(task, 'task.schema.json')
        task_type = task['task_type']
        if task_type not in required or task_type in answer:
            raise ValueError(f'Unexpected or duplicate task type: {task_type}')
        answer[task_type] = sorted(key for key in required[task_type] if key in task)
    return answer


def _answer_transport_verification_requirements(documents: list[dict[str, Any]]) -> dict[str, Any]:
    task, policy = documents
    _require_schema(task, 'task.schema.json')
    _require_schema(policy, 'verification_policy.schema.json')
    unit_ids = [unit['load_unit_id'] for unit in task['payload']['load_units']]
    if len(unit_ids) != 1:
        raise ValueError('The controlled example expects one load unit')
    unit_id = unit_ids[0]
    selected = [requirement for requirement in policy['requirements']
                if requirement['target']['kind'] == 'load_unit' and
                requirement['target']['load_unit_id'] == unit_id and
                requirement['target'].get('phase') == 'delivery' and
                requirement['checkpoint'] == 'after_unloading']
    gate = next(gate for gate in policy['gates'] if gate['gate'] == 'task_completion')
    required_ids = {requirement['requirement_id'] for requirement in selected}
    return {
        'task_type': task['task_type'],
        'load_unit_id': unit_id,
        'policy_identity_matches': (
            policy['policy_id'] == task['verification_policy_ref']['policy_id'] and
            policy['policy_revision'] == task['verification_policy_ref']['policy_revision']),
        'delivery_check_ids': sorted(requirement['target']['check_id'] for requirement in selected),
        'completion_gate': gate['gate'],
        'completion_rule': gate['completion'],
        'delivery_requirements_in_completion_gate': required_ids.issubset(set(gate['requirements'])),
        # Declared requirements only: no executed observations or accepted evidence in this CQ.
        'execution_evidence_assessed': False,
    }


def _answer_execution_lifecycle(documents: list[dict[str, Any]]) -> dict[str, Any]:
    state, command = documents
    _require_schema(state, 'robot_state.schema.json')
    _require_schema(command, 'command.schema.json')
    current = state['current_execution']
    return {
        'robot_id': state['robot_id'],
        'accepted_task_id': current['task_id'],
        'execution_id_matches': current['execution_id'] == command['execution_id'],
        'revision_matches': current['task_revision'] == command['task_revision'],
        'ready_before_start': current['status'] == command['expected_state'] == 'READY',
        'command_ack_in_state': 'last_command' in state,
    }


def _answer_command_feedback(documents: list[dict[str, Any]]) -> dict[str, Any]:
    command, ack, transition = documents
    _require_schema(command, 'command.schema.json')
    _require_schema(ack, 'feedback.schema.json')
    _require_schema(transition, 'feedback.schema.json')
    return {
        'ack_status': ack['data']['status'],
        'command_id_matches': ack['data']['command_id'] == command['command_id'],
        'transition_status': transition['data']['status'],
        'same_execution': all(document['execution_id'] == command['execution_id']
                              for document in (ack, transition)),
        'running_is_distinct_from_ack': ack['event_type'] != transition['event_type'],
    }


def _answer_ifc_targets(documents: list[dict[str, Any]]) -> dict[str, Any]:
    (task,) = documents
    _require_schema(task, 'task.schema.json')
    refs = [item['element_ref'] for item in task['targets']]
    return {
        'target_count': len(refs),
        'model_revision_declared': all(item.get('model_ref') and item.get('revision_ref') for item in refs),
        'all_have_global_id': all(bool(item.get('global_id')) for item in refs),
        'element_type': refs[0].get('ifc_type'),
        'model_existence_verified': False,
    }


ASSESSORS = {
    'robot_composition': _answer_robot_composition,
    'navigation_dependencies': _answer_navigation_dependencies,
    'navigation_spatial_reference': _answer_navigation_spatial_reference,
    'task_specialization': _answer_task_specialization,
    'transport_verification_requirements': _answer_transport_verification_requirements,
    'execution_lifecycle': _answer_execution_lifecycle,
    'command_feedback': _answer_command_feedback,
    'ifc_targets': _answer_ifc_targets,
}


def assess_question(question: dict[str, Any]) -> dict[str, Any]:
    """Return an answer with an independently predefined expected-answer comparison."""
    documents = [_read_document(name) for name in question['sources']]
    answer = ASSESSORS[question['kind']](documents)
    expected = question['expected_answer']
    return {
        'id': question['id'],
        'question': question['question'],
        'source_files': question['sources'],
        'expected_answer': expected,
        'observed_answer': answer,
        'matches_expected': answer == expected,
        'assessment_scope': 'OFFLINE_DECLARED_INFORMATION_ONLY',
    }


def _dataset_sha256(questions: list[dict[str, Any]]) -> str:
    digest = sha256()
    files = {QUESTIONS.resolve()}
    for question in questions:
        files.update((ROOT / name).resolve() for name in question['sources'])
    for path in sorted(files):
        digest.update(path.relative_to(ROOT).as_posix().encode('utf-8'))
        digest.update(b'\0')
        digest.update(path.read_bytes())
        digest.update(b'\0')
    return digest.hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description='Offline RQ1 competency-question assessment')
    parser.add_argument('--output', type=Path,
                        default=ROOT / 'experimental_evaluation' / 'results' / 'competency_questions')
    parser.add_argument('--strict', action='store_true',
                        help='Return nonzero if a predefined answer differs or a question raises an error')
    args = parser.parse_args(argv)
    questions = load_questions()
    rows = []
    for question in questions:
        try:
            rows.append(assess_question(question))
        except (ValueError, KeyError, TypeError, StopIteration) as exc:
            rows.append({'id': question['id'], 'question': question['question'],
                         'source_files': question['sources'],
                         'expected_answer': question['expected_answer'],
                         'observed_answer': None, 'matches_expected': False,
                         'error': str(exc), 'assessment_scope': 'OFFLINE_DECLARED_INFORMATION_ONLY'})
    matched = sum(row['matches_expected'] for row in rows)
    report = {
        'assessment': 'CQ1-CQ8: offline representational and execution-contract coverage',
        'generated_at_utc': datetime.now(timezone.utc).isoformat(),
        'dataset_sha256': _dataset_sha256(questions),
        'total': len(rows), 'matches_expected': matched,
        'not_counted_in_e1_to_e4': True,
        'runtime_admission': 'NOT_ASSESSED',
        'physical_evidence': 'NOT_ASSESSED',
        'questions': rows,
    }
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / 'questions.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    with (args.output / 'questions.csv').open('w', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fieldnames=('id', 'question', 'matches_expected', 'assessment_scope'))
        writer.writeheader()
        writer.writerows({key: row[key] for key in writer.fieldnames} for row in rows)
    print(f'Competency-question assessment: {matched}/{len(rows)} matched predeclared answers')
    for row in rows:
        label = 'MATCH' if row['matches_expected'] else 'MISMATCH'
        print(f"  {row['id']}: {label}" + (f" ({row['error']})" if 'error' in row else ''))
    return int(args.strict and matched != len(rows))


if __name__ == '__main__':
    raise SystemExit(main())
