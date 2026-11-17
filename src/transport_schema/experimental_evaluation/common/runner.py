"""Offline comparisons using existing Backbone APIs; no robot execution or new validators."""
from __future__ import annotations

from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from time import perf_counter
from typing import Any

from backbone_contracts.validation.schema_validator import SchemaValidator
from backbone_contracts.storage.contract_catalog import CONTRACT_TYPES
from backbone_contracts.validation.robot_state_validator import (RobotStateValidator,
                                                                  RobotStateProfileContext, StateContext)
from backbone_contracts.validation.task_contract_validator import TaskContractValidator
from backbone_contracts.storage.contract_catalog import CONTRACT_TYPES
from backbone_contracts.validation.result import ValidationReport
from backbone_contracts.validation.snapshot_decision import decide_snapshot
from backbone_contracts.validation.document_validator import RelatedDocumentValidator
from backbone_contracts.verification.task_outcome import TaskOutcomeEvaluator
from backbone_contracts.validation.robot_profile_validator import RobotProfileValidator
from backbone_contracts.validation.spatial_registration_validator import SpatialRegistrationValidator
from backbone_contracts.validation.composite_task_validator import CompositeTaskValidator
from backbone_contracts.resolution.engine import ResolutionEngine
from backbone_contracts.verification.policy_gates import VerificationGateEvaluator
from backbone_contracts.validation.verification_policy_validator import VerificationPolicyValidator

from .cases import ROOT, fixture, patch

START = '2026-11-03T10:00:00Z'
NOW = '2026-11-03T10:05:00Z'
EXECUTION_ID = 'offline_simulated_execution_01'


@lru_cache(maxsize=1)
def _e1_validators():
    """Reuse immutable schema resources and validator settings between cases."""
    schemas = SchemaValidator()
    return (schemas, RobotStateValidator(schema_validator=schemas),
            RobotProfileValidator(schema_validator=schemas),
            SpatialRegistrationValidator(schemas=schemas),
            CompositeTaskValidator(schemas=schemas))


def _e1(case):
    """One document per case; no profiles, related resources, or runtime admission."""
    family = 'E1_structural_local'
    kind = case['kind']
    document = patch(fixture(family, case['fixture']), case.get('changes', []))
    schema_name = ('robot_state.schema.json' if kind == 'robot_state' else
                   CONTRACT_TYPES[kind][0].schema_name)
    schemas, state_validator, profile_validator, registration_validator, task_validator = _e1_validators()
    baseline = schemas.check(document, schema_name)
    if not baseline.valid:
        # Local consistency checks only run after a structurally valid document.
        return baseline.decision, baseline.decision, [f.code for f in baseline.findings]
    if kind == 'robot_state':
        proposed = state_validator.check(document, context=StateContext())
    elif kind == 'robot_profile':
        proposed = profile_validator.check(document)
    elif kind == 'spatial_registration':
        proposed = registration_validator.check(document, local_only=True)
    elif kind == 'task':
        proposed = task_validator.check(document, require_children=False)
    else:
        # Reuse existing model-local checks; do not resolve any external references.
        model = CONTRACT_TYPES[kind][0](document, validate=False)
        proposed = schemas.check(document, schema_name)
        proposed.extend(model.check_local())
    return baseline.decision, proposed.decision, [f.code for f in proposed.findings]


# L3 diagnostics are projected from one combined TaskContractValidator report.
# There is no independent L3-only public execution API in v3.23.0.
L3_CODES = frozenset({
    'TASK.ROBOT', 'TASK.CAPABILITIES_ROBOT', 'TASK.PROFILE_REVISION',
    'TASK.CAPABILITY', 'TASK.ZONE_UNKNOWN', 'TASK.CARRIER_UNKNOWN',
    'TASK.CONTEXT_ROBOT', 'TASK.CONTEXT_PROFILE', 'TASK.GOAL_FRAME_MISMATCH',
    'TASK.PROFILE_REQUIRED', 'TASK.CAPABILITIES_REQUIRED', 'TASK.ZONES_REQUIRED',
    'TASK.CONTEXT_MISSING', 'TASK.ISSUE_POLICY_ID', 'TASK.ISSUE_POLICY_MISSING',
    'TASK.RULE_MISSING', 'TASK.RULE_MISMATCH', 'TASK.VERIFICATION_POLICY_MISSING',
})


@lru_cache(maxsize=1)
def _e2_validators():
    return SchemaValidator(), TaskContractValidator()


def _e2(case):
    """L1+L2 controls, L3 projected diagnostics, full L1-L4 static screening."""
    name = 'E2_cross_contract'
    documents = {key: fixture(name, file) for key, file in (
        ('task', 'task.json'), ('profile', 'profile.json'),
        ('capabilities', 'capabilities.json'), ('zones', 'zones.json'),
        ('operating_context', 'operating_context.json'))}
    for key, changes in case.get('changes', {}).items():
        documents[key] = patch(documents[key], changes)
    for key in case.get('omit', []):
        documents[key] = None
    task = documents.pop('task')
    schemas, validator = _e2_validators()
    # Local baseline: each supplied contract independently, with NO companion references.
    local = ValidationReport()
    for key, kind in (('task', 'task'), ('profile', 'robot_profile'),
                      ('capabilities', 'capabilities'), ('zones', 'semantic_zones'),
                      ('operating_context', 'operating_context')):
        value = task if key == 'task' else documents[key]
        if value is None:
            continue
        model_cls = CONTRACT_TYPES[kind][0]
        local_report = schemas.check(value, model_cls.schema_name)
        if local_report.valid and hasattr(model_cls, 'check_local'):
            local_report.extend(model_cls(value, validate=False).check_local())
        local.extend(local_report)
    full = validator.check(task, **documents)
    l3_findings = [finding for finding in full.findings if finding.code in L3_CODES]
    l3 = ('REJECTED' if any(f.severity == 'ERROR' for f in l3_findings) else
          'REVIEW_REQUIRED' if any(f.severity == 'UNKNOWN' or f.blocking for f in l3_findings)
          else local.decision)
    return (local.decision, l3, full.decision,
            [f.code for f in full.findings])

@lru_cache(maxsize=32)
def _e3_engine(mode: str, kind: str):
    return ResolutionEngine(mode, document_type=kind)


def _e3(case):
    family = 'E3_resolution'
    kind = case.get('document_type', 'robot_state')
    state = patch(fixture(family, case.get('fixture', 'state.json')),
                  case.get('changes', []))
    mode = case['mode']
    if kind == 'robot_state':
        baseline_report = RobotStateValidator().check(state)
    else:
        baseline_report = RelatedDocumentValidator(kind).check(state)
    baseline = decide_snapshot(baseline_report)
    registry_root = (ROOT / 'offline' / family / 'fixtures'
                     if case.get('use_registry') else None)
    result = _e3_engine(mode, kind).resolve(
        state, include_optional=case.get('include_optional', False),
        registry_root=registry_root)

    def locate(pointer):
        current = result.candidate
        for token in pointer.strip('/').split('/'):
            if not token:
                continue
            if isinstance(current, dict) and token not in current:
                return {'present': False}
            current = current[int(token)] if isinstance(current, list) else current[token]
        return {'present': True, 'value': current}

    observed = {p: locate(p) for p in case.get('inspect_paths', [])}
    actions = [a.action + ':' + a.path for a in result.actions]
    return baseline, result.snapshot_outcome, actions, observed, [a.__dict__ for a in result.actions]

@lru_cache(maxsize=1)
def _e4_gate():
    return VerificationGateEvaluator()


@lru_cache(maxsize=1)
def _e4_outcome():
    return TaskOutcomeEvaluator()


def _e4_task_outcome(case):
    """Replay synthetically reported navigation feedback through the full evaluator."""
    family = 'E4_verification'
    task = fixture(family, 'navigation_task.json')
    feedback = fixture(family, 'navigation_feedback.json')['events']
    if case.get('feedback_omit_all'):
        feedback = []
    if 'feedback_remove_index' in case:
        feedback.pop(case['feedback_remove_index'])
    if case.get('feedback_keep_first'):
        feedback = feedback[:1]
    if case.get('feedback_duplicate_last'):
        feedback.append(dict(feedback[-1]))
    if case.get('feedback_changes'):
        feedback = patch(feedback, case['feedback_changes'])
    result = _e4_outcome().evaluate(
        task, feedback, execution_id='exec_navigation_001',
        started_at='2026-10-29T17:00:00Z',
        evaluated_at='2026-10-29T17:03:00Z', max_feedback_age_s=300)
    return ('COMPLETED', result['outcome'],
            [item for item in result['reporting'].get('problems', [])], result)


def _e4(case):
    family = 'E4_verification'
    task, policy = fixture(family, 'task.json'), fixture(family, 'policy.json')
    rules = {r['verification_rule_id']: r for r in
             [fixture(family, 'transport_rule.json'), fixture(family, 'navigation_rule.json')]}
    targets = VerificationPolicyValidator._targets(task)
    checks_by_checkpoint: dict[str, list[dict]] = {}
    observations = []
    for req in policy['requirements']:
        key = VerificationPolicyValidator._target_key(req)
        _, phase, checkpoint = targets[key[:-1]]
        rid = req['requirement_id']
        assessment = case.get('statuses', {}).get(rid, 'PASS')
        eid = 'simulated_' + rid
        checks_by_checkpoint.setdefault(checkpoint, []).append({
            'check_id': key[-1], 'status': assessment,
            'evidence_ids': [eid] if assessment != 'UNKNOWN' else []})
        if rid in case.get('missing_observations', []):
            continue
        verifier = req['required_verifiers'][0]
        observation = {
            'evidence_id': eid, 'task_id': task['task_id'],
            'task_revision': task['task_revision'], 'execution_id': EXECUTION_ID,
            'robot_id': task['robot_id'], 'phase': phase, 'check_id': key[-1],
            'observed_at': '2026-11-03T10:02:00Z' if rid == 'loading_secured' else '2026-11-03T10:01:00Z',
            'checkpoint': checkpoint,
        }
        if verifier['type'] == 'human':
            observation['actor_id'] = verifier['actor_id']
        observations.append(patch(observation, case.get('observation_changes', {}).get(rid, [])))
    checks = [{'checkpoint': name, 'checks': values} for name, values in checks_by_checkpoint.items()]
    for rid in case.get('missing_checks', []):
        requirement = next(r for r in policy['requirements'] if r['requirement_id'] == rid)
        key = VerificationPolicyValidator._target_key(requirement)
        checkpoint = targets[key[:-1]][2]
        for group in checks:
            if group['checkpoint'] == checkpoint:
                group['checks'][:] = [item for item in group['checks']
                                     if item['check_id'] != key[-1]]
    if case.get('duplicate_observation'):
        observations.append(dict(next(o for o in observations if o['evidence_id'] ==
                                      'simulated_' + case['duplicate_observation'])))
    trust = (frozenset(o['evidence_id'] for o in observations)
             if case.get('trusted', True) else frozenset())
    result = _e4_gate().evaluate(
        policy, task, checks, rules=rules, execution_id=EXECUTION_ID,
        max_age_s=300, started_at=START, evaluated_at=NOW,
        observations=observations, trusted_evidence_ids=trust)
    # Deliberately naive baseline: a reported COMPLETED status without checking evidence.
    return 'COMPLETED', result['decision'], [r['requirement_id'] + ':' + r['assessment']
                                            for r in result['requirements']], result


def evaluate_case(family: str, case: dict, expected: dict) -> dict:
    """Assess predeclared labels; no outputs are used to define ground truth."""
    started = perf_counter()
    if family == 'E1_structural_local':
        baseline, proposed, findings = _e1(case)
        extra = {}
    elif family == 'E2_cross_contract':
        try:
            baseline, l3, proposed, findings = _e2(case)
            extra = {'l3_projection': l3, 'l3_projection_is_standalone': False,
                     'mechanism': expected.get('mechanism', 'UNCLASSIFIED')}
        except (KeyError, TypeError, ValueError) as exc:
            baseline = 'EVALUATOR_ERROR'
            proposed = 'EVALUATOR_ERROR'
            findings = []
            extra = {'evaluator_error': f'{type(exc).__name__}: {exc}'}
    elif family == 'E3_resolution':
        baseline, proposed, findings, observed, actions = _e3(case)
        extra = {'observed_paths': observed, 'resolution_actions': actions,
                 'document_type': case.get('document_type', 'robot_state'),
                 'mode': case['mode'], 'category': expected.get('category', 'unspecified')}
    elif family == 'E4_verification':
        if case.get('pathway') == 'outcome':
            baseline, proposed, findings, outcome = _e4_task_outcome(case)
            extra = {'pathway': 'outcome', 'reporting': outcome['reporting'],
                     'verification': outcome['verification']}
        else:
            baseline, proposed, findings, gate = _e4(case)
            extra = {'pathway': 'gate', 'gates': gate['gates'],
                     'requirements': gate['requirements']}
    else:
        raise ValueError('Unknown experiment family')
    elapsed = (perf_counter() - started) * 1000
    path_match = all(
        isinstance(extra.get('observed_paths', {}).get(pointer), dict) and
        all(extra['observed_paths'][pointer].get(key) == value for key, value in target.items())
        for pointer, target in expected.get('observed_paths', {}).items())
    code_match = all(code in findings for code in expected.get('required_findings', []))
    baseline_match = baseline == expected['baseline']
    proposed_match = proposed == expected['proposed'] and code_match and path_match
    return {'case_id': case['case_id'], 'family': family,
            **({'kind': case['kind'], 'category': case['category'], 'scenario': case['scenario']}
               if family == 'E1_structural_local' else {}),
            'baseline': baseline, 'proposed': proposed,
            'expected_baseline': expected['baseline'], 'expected_proposed': expected['proposed'],
            'baseline_match': baseline_match, 'proposed_match': proposed_match,
            'findings': findings, 'elapsed_ms': round(elapsed, 3),
            'runtime_admission': 'NOT_ASSESSED', **extra}
