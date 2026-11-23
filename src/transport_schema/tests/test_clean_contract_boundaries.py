"""Reject removed contract paths without altering physical evidence assessments."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import json

import pytest

from backbone_contracts.schema_registry import SchemaRegistry
from backbone_contracts.validation.verification_policy_validator import VerificationPolicyValidator
from backbone_contracts.verification.task_outcome import TaskOutcomeEvaluator


ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / 'examples'


def example(path: str) -> dict:
    return json.loads((EXAMPLES / path).read_text())


def test_old_verification_policy_and_navigation_only_fields_are_rejected():
    current = example('policy_workflow/transport.policy.json')
    old = deepcopy(current)
    old['schema_version'] = '1.2'
    assert SchemaRegistry().validate_errors(old, 'verification_policy.schema.json')
    current['navigation'] = {'max_pose_age_s': 5.0}
    assert SchemaRegistry().validate_errors(current, 'verification_policy.schema.json')


@pytest.mark.parametrize('filename', [
    'navigation.example.json', 'transport.example.json', 'inspection.example.json'
])
def test_executable_tasks_require_current_schema_and_policy(filename):
    task = example('tasks/' + filename)
    assert not SchemaRegistry().validate_errors(task, 'task.schema.json')
    old = deepcopy(task)
    old['schema_version'] = '1.6'
    assert SchemaRegistry().validate_errors(old, 'task.schema.json')
    missing = deepcopy(task)
    missing.pop('verification_policy_ref')
    assert SchemaRegistry().validate_errors(missing, 'task.schema.json')


def test_composite_parent_remains_distinct_and_never_holds_leaf_policy():
    parent = example('tasks/composite.inspect_and_deliver.example.json')
    assert not SchemaRegistry().validate_errors(parent, 'task.schema.json')
    parent['verification_policy_ref'] = {'policy_id': 'unexpected', 'policy_revision': 1}
    assert SchemaRegistry().validate_errors(parent, 'task.schema.json')


def test_map_identity_is_forbidden_in_state_even_if_localization_is_good():
    state = example('robot_states/robot_state.husky_fixed.json')
    assert state['schema_version'] == '3.0'
    assert not SchemaRegistry().validate_errors(state, 'robot_state.schema.json')
    state['subsystems']['mobile_base']['localization']['map_ref'] = 'MAP_LAB'
    assert SchemaRegistry().validate_errors(state, 'robot_state.schema.json')
    state['subsystems']['mobile_base']['localization'].pop('map_ref')
    state['subsystems']['mobile_base']['localization']['map_revision'] = 'r3'
    assert SchemaRegistry().validate_errors(state, 'robot_state.schema.json')


def test_policy_free_task_cannot_complete_even_with_executor_feedback():
    task = example('tasks/navigation.example.json')
    task.pop('verification_policy_ref')
    events = json.loads((EXAMPLES / 'feedback/navigation.example.json').read_text())
    result = TaskOutcomeEvaluator().evaluate(
        task, events, execution_id='exec_navigation_001',
        started_at='2026-10-29T17:00:00Z', evaluated_at='2026-10-29T17:03:00Z',
        max_feedback_age_s=300)
    assert result['outcome'] == 'CONTRACT_INCONSISTENT'
    assert result['outcome'] != 'VERIFIED_COMPLETED'


def test_executable_examples_resolve_their_exact_policies_and_checks():
    rule_files = (EXAMPLES / 'verification_rules').glob('*.json')
    rules = {}
    for path in rule_files:
        doc = json.loads(path.read_text())
        rules[doc['verification_rule_id']] = doc
    for task_path in sorted((EXAMPLES / 'tasks').glob('*.json')):
        if '.schema_only.' in task_path.name or task_path.name.startswith('composite.'):
            continue
        task = json.loads(task_path.read_text())
        if task['task_type'] == 'lifting':
            # Lifting variants share the independently tested lifting_example.json policy.
            continue
        policy = example('verification_policies/policy.' + task_path.name)
        report = VerificationPolicyValidator().check(policy, task, rules=rules)
        assert report.valid, (task_path.name, report.findings)


def test_current_readme_and_no_historical_profile_fixtures():
    assert (ROOT / 'README.md').is_file()
    assert (ROOT.parents[1] / 'README.md').is_file()
    assert not (ROOT / 'docs/legacy_profile_contexts').exists()
