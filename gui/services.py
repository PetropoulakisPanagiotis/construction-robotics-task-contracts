"""Stateless offline web adapters around existing Backbone contract APIs.

The workspace and any uploaded JSON remain caller-owned. Nothing in this module
attests evidence, grants admission, writes a registry, or controls a robot.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from copy import deepcopy
from functools import lru_cache
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Mapping
import json

import yaml

from backbone_contracts.resolution.config import (
    PolicySelection, ResolutionRules, load_all_rules, load_policy_selection,
    load_rules,
)
from backbone_contracts.resolution.contracts import get_contract
from backbone_contracts.resolution.engine import ResolutionEngine
from backbone_contracts.resolution.trusted_sources import TrustedSources
from backbone_contracts.schema_registry import SchemaRegistry
from backbone_contracts.storage.contract_catalog import CONTRACT_TYPES
from backbone_contracts.storage.json_codec import strict_json_loads, strict_json_value_loads
from backbone_contracts.validation.document_validator import RelatedDocumentValidator
from backbone_contracts.validation.environment_checks import _safe_uri
from backbone_contracts.validation.result import ValidationReport
from backbone_contracts.validation.operating_context_validator import RobotOperatingContextValidator
from backbone_contracts.validation.robot_profile_validator import RobotProfileValidator
from backbone_contracts.validation.robot_state_validator import (
    RobotStateProfileContext, RobotStateValidator,
)
from backbone_contracts.validation.schema_validator import SchemaValidator
from backbone_contracts.validation.semantic_environment_validator import SemanticEnvironmentValidator
from backbone_contracts.validation.spatial_registration_validator import SpatialRegistrationValidator
from backbone_contracts.validation.task_contract_validator import TaskContractValidator
from backbone_contracts.validation.task_command_validator import TaskCommandValidator
from backbone_contracts.validation.verification_policy_validator import VerificationPolicyValidator
from backbone_contracts.validation.verification_rule_validator import VerificationRuleValidator
from backbone_contracts.verification.task_outcome import TaskOutcomeEvaluator
from backbone_contracts.types.enums import Severity


MAX_DOCUMENTS = 240
MAX_DOCUMENT_CHARS = 1_000_000
SCHEMA_BY_KIND = {
    **{kind: model.schema_name for kind, (model, *_rest) in CONTRACT_TYPES.items()},
    'robot_state': 'robot_state.schema.json',
    'review': 'verification_review.schema.json',
    'resolution_selection': 'resolution_policy_selection.schema.json',
    'resolution_rules': 'resolution_rules.schema.json',
}
OTHER_KINDS = ('observation', 'evidence_binding', 'execution_binding', 'child_outcome', 'other')
KINDS = tuple(SCHEMA_BY_KIND) + OTHER_KINDS
SCHEMAS = SchemaRegistry()
STRUCTURE = SchemaValidator(SCHEMAS)


@dataclass(frozen=True)
class WorkspaceDocument:
    file_id: str
    path: str
    kind: str
    value: Any
    parse_error: str = ''


def guess_kind(value: Any, filename: str = '') -> str:
    """Suggest a document role; never substitute this for schema validation."""
    if not isinstance(value, dict):
        return 'other'
    if 'policy_revision' in value and 'requirements' in value and 'gates' in value:
        return 'verification_policy'
    if 'review_id' in value and 'requirement_id' in value:
        return 'review'
    if 'resolution_policy' in value and 'document_type' in value:
        return 'resolution_selection'
    if 'schema_name' in value and 'rules' in value and 'document_type' in value:
        return 'resolution_rules'
    if 'task_id' in value and 'task_type' in value and 'task_revision' in value:
        return 'task'
    if ('event_id' in value and 'event_type' in value and 'execution_id' in value and
            'captured_at' in value):
        return 'evidence_record'
    if 'event_id' in value and 'event_type' in value and 'execution_id' in value:
        return 'feedback'
    if all(key in value for key in ('event_id', 'phase', 'checkpoint', 'check_id', 'method')):
        return 'evidence_binding'
    if 'evidence_id' in value and 'check_id' in value and 'checkpoint' in value:
        return 'observation'
    if 'verification_rule_id' in value and 'task_type' in value:
        return 'verification_rule'
    if 'policy_set_id' in value and 'policies' in value:
        return 'issue_policies'
    if 'registration_id' in value and 'source' in value and 'target' in value:
        return 'spatial_registration'
    if 'environment_id' in value and 'revision' in value:
        return 'environment_resource'
    if 'zones' in value and 'revision' in value:
        return 'semantic_zones'
    if 'policy_id' in value and 'policy_revision' in value:
        return 'verification_policy'
    if 'command_id' in value and 'action' in value and 'expected_state' in value:
        return 'command'
    if 'capability_revision' in value and 'capability_profiles' in value:
        return 'capabilities'
    if 'profile_revision' in value and 'sensors' in value and 'attachments' in value:
        return 'robot_profile'
    if 'robot_id' in value and 'authorized_zone_refs' in value and 'revision' in value:
        return 'operating_context'
    if 'robot_id' in value and 'operational_state' in value and 'subsystems' in value:
        return 'robot_state'
    if 'observed' in value and 'event_id' in value:
        return 'evidence_record'
    if 'execution_id' in value and 'bindings' in value and 'task_id' in value:
        return 'composite_execution'
    if filename.endswith('.rule.json') and 'loading' in value:
        return 'verification_rule'
    return 'other'


def parse_workspace(raw_documents: Any) -> list[WorkspaceDocument]:
    if not isinstance(raw_documents, list) or len(raw_documents) > MAX_DOCUMENTS:
        raise ValueError(f'Expected at most {MAX_DOCUMENTS} workspace documents')
    documents: list[WorkspaceDocument] = []
    ids: set[str] = set()
    for i, data in enumerate(raw_documents):
        if not isinstance(data, dict):
            raise ValueError(f'Document {i} must be an object')
        file_id = data.get('id')
        path = data.get('path')
        raw = data.get('text')
        kind = data.get('kind', 'auto')
        if not isinstance(file_id, str) or not file_id or file_id in ids:
            raise ValueError('Document IDs must be unique nonempty strings')
        if not isinstance(path, str) or not path or len(path) > 500:
            raise ValueError(f'{file_id}: invalid display path')
        if not isinstance(raw, str) or len(raw) > MAX_DOCUMENT_CHARS:
            raise ValueError(f'{path}: JSON text is missing or too large')
        if kind != 'auto' and kind not in KINDS:
            raise ValueError(f'{path}: unsupported kind {kind!r}')
        ids.add(file_id)
        try:
            value = strict_json_value_loads(raw)
            error = ''
        except (ValueError, TypeError) as exc:
            value = None
            error = str(exc)
        documents.append(WorkspaceDocument(file_id, path,
                                            guess_kind(value, path) if kind == 'auto' else kind,
                                            value, error))
    return documents


def _issue(code: str, message: str, *, stage: str = 'consistency',
           blocking: bool = True, severity: str | None = None) -> dict[str, Any]:
    return {'stage': stage, 'severity': severity or ('ERROR' if blocking else 'UNKNOWN'),
            'code': code, 'message': message, 'path': '', 'blocking': blocking}


def _report(findings: list[dict[str, Any]]) -> dict[str, Any]:
    valid = not any(f['severity'] == 'ERROR' or f.get('blocking') for f in findings)
    decision = ('REJECTED' if any(f['severity'] == 'ERROR' for f in findings) else
                'REVIEW_REQUIRED' if any(f['severity'] == 'UNKNOWN' or f.get('blocking') for f in findings)
                else 'VALID')
    return {'valid': valid, 'decision': decision, 'findings': findings}


def _combine(*reports: ValidationReport) -> dict[str, Any]:
    all_findings: list[dict[str, Any]] = []
    for report in reports:
        all_findings.extend(f.to_dict() for f in report.findings)
    return _report(all_findings)


class DocumentIndex:
    """Explicit ID/revision matching; never pick a revision or duplicate at random."""

    def __init__(self, documents: list[WorkspaceDocument]):
        self.documents = documents
        self.by_id = {d.file_id: d for d in documents}
        self.by_kind: dict[str, list[WorkspaceDocument]] = defaultdict(list)
        for doc in documents:
            if not doc.parse_error and isinstance(doc.value, dict):
                self.by_kind[doc.kind].append(doc)

    def matches(self, kind: str, **identity: Any) -> list[WorkspaceDocument]:
        return [doc for doc in self.by_kind[kind] if all(doc.value.get(k) == v for k, v in identity.items())]

    def one(self, kind: str, **identity: Any) -> WorkspaceDocument | None:
        found = self.matches(kind, **identity)
        if len(found) > 1:
            raise ValueError(f'Ambiguous {kind} reference {identity}: {len(found)} matching documents')
        return found[0] if found else None

    def for_task(self, task: Mapping[str, Any]) -> dict[str, Any]:
        robot_id = task.get('robot_id')
        profile_doc = self.one('robot_profile', robot_id=robot_id)
        profile = profile_doc.value if profile_doc else None
        profile_revision = profile.get('profile_revision') if profile else None
        capabilities_doc = self.one('capabilities', robot_id=robot_id, profile_revision=profile_revision) if profile else self.one('capabilities', robot_id=robot_id)
        context_doc = self.one('operating_context', robot_id=robot_id, profile_revision=profile_revision) if profile else self.one('operating_context', robot_id=robot_id)
        zones_docs = self.by_kind['semantic_zones']
        if len(zones_docs) > 1:
            raise ValueError('Multiple semantic-zones datasets loaded: choose one')
        resources: dict[str, dict] = {}
        for doc in self.by_kind['environment_resource']:
            key = doc.value.get('environment_id')
            if key in resources:
                raise ValueError(f'Ambiguous environment resource: {key}')
            resources[key] = doc.value
        rules: dict[str, dict] = {}
        for doc in self.by_kind['verification_rule']:
            key = doc.value.get('verification_rule_id')
            if key in rules:
                raise ValueError(f'Ambiguous verification rule: {key}')
            rules[key] = doc.value
        policies: dict[tuple[str, int], dict] = {}
        for doc in self.by_kind['verification_policy']:
            value = doc.value
            key = (value.get('policy_id'), value.get('policy_revision'))
            if key in policies:
                raise ValueError(f'Ambiguous verification policy revision: {key}')
            policies[key] = value
        policy_ref = task.get('verification_policy_ref', {})
        policy = policies.get((policy_ref.get('policy_id'), policy_ref.get('policy_revision')))
        policy_doc = self.one('issue_policies', policy_set_id=task.get('issue_policy_set_id'))
        return {
            'profile': profile,
            'capabilities': capabilities_doc.value if capabilities_doc else None,
            'operating_context': context_doc.value if context_doc else None,
            'zones': zones_docs[0].value if zones_docs else None,
            'resources': resources or None,
            'rules': rules or None,
            'issue_policies': policy_doc.value if policy_doc else None,
            'verification_policy': policy,
            'verification_policies': policies,
        }

    def registrations(self) -> dict[str, dict]:
        """Use one explicitly loaded revision per registration ID; no latest guessing."""
        result = {}
        for doc in self.by_kind['spatial_registration']:
            key = doc.value.get('registration_id')
            if key in result:
                raise ValueError(f'Multiple revisions loaded for spatial registration {key}; select one')
            result[key] = doc.value
        return result

    def children(self) -> list[dict[str, Any]]:
        return [doc.value for doc in self.by_kind['task'] if doc.value.get('task_type') != 'composite']


def _schema_report(doc: WorkspaceDocument) -> ValidationReport:
    report = ValidationReport()
    if doc.parse_error:
        report.add('parse', Severity.ERROR.value, 'JSON.PARSE', doc.parse_error, blocking=True)
        return report
    schema = SCHEMA_BY_KIND.get(doc.kind)
    if schema:
        return STRUCTURE.check(doc.value, schema)
    report.add('structure', Severity.UNKNOWN.value, 'GUI.SCHEMA_UNASSIGNED',
               f'{doc.kind} has no Backbone contract schema assigned; not accepted as proof')
    return report


def _local_report(doc: WorkspaceDocument, index: DocumentIndex) -> ValidationReport:
    if not isinstance(doc.value, dict):
        return ValidationReport()
    if doc.kind == 'resolution_selection':
        with TemporaryDirectory(prefix='backbone_gui_') as tmp:
            path = Path(tmp) / 'selection.yaml'
            path.write_text(yaml.safe_dump(doc.value), encoding='utf-8')
            load_policy_selection(path)
        return ValidationReport()
    if doc.kind == 'resolution_rules':
        if not isinstance(doc.value.get('document_type'), str):
            raise ValueError('Resolution rule document_type missing')
        with TemporaryDirectory(prefix='backbone_gui_') as tmp:
            path = Path(tmp) / 'rules.yaml'
            path.write_text(yaml.safe_dump(doc.value), encoding='utf-8')
            load_rules(path, document_type=doc.value['document_type'])
        return ValidationReport()
    if doc.kind == 'verification_rule':
        caps = index.matches('capabilities', robot_id=doc.value.get('robot_id')) if doc.value.get('robot_id') else []
        return VerificationRuleValidator(STRUCTURE).check(doc.value, capabilities=caps[0].value if len(caps) == 1 else None)
    if doc.kind == 'robot_state':
        validator = RobotStateValidator(STRUCTURE)
        profile = index.one('robot_profile', robot_id=doc.value.get('robot_id'), profile_revision=doc.value.get('profile_revision'))
        context = validator.make_context(profile=RobotStateProfileContext.from_profile(profile.value)) if profile else None
        return validator.check(doc.value, context=context)
    if doc.kind in CONTRACT_TYPES and doc.kind not in ('task', 'verification_policy'):
        return RelatedDocumentValidator(doc.kind, schemas=SCHEMAS).check(doc.value)
    return ValidationReport()


def _cross_report(doc: WorkspaceDocument, index: DocumentIndex) -> ValidationReport:
    report = ValidationReport()
    if not isinstance(doc.value, dict):
        return report
    if doc.kind == 'task':
        companion = index.for_task(doc.value)
        children = index.children() if doc.value.get('task_type') == 'composite' else None
        return TaskContractValidator(STRUCTURE).check(doc.value, children=children,
                                                      registrations=index.registrations(), **companion)
    if doc.kind == 'robot_profile':
        cap = index.one('capabilities', robot_id=doc.value.get('robot_id'),
                        profile_revision=doc.value.get('profile_revision'))
        if cap is not None:
            report.extend(RobotProfileValidator(STRUCTURE).check(doc.value, capabilities=cap.value))
        else:
            report.add('reference', Severity.UNKNOWN.value, 'GUI.CAPABILITIES_UNLOADED',
                       'No matching capabilities revision loaded; profile/capability consistency unchecked')
    if doc.kind == 'capabilities':
        profile = index.one('robot_profile', robot_id=doc.value.get('robot_id'),
                            profile_revision=doc.value.get('profile_revision'))
        if profile is not None:
            report.extend(RelatedDocumentValidator('capabilities', schemas=SCHEMAS,
                                                   profile=profile.value).check(doc.value))
        else:
            report.add('reference', Severity.UNKNOWN.value, 'GUI.PROFILE_UNLOADED',
                       'No matching robot profile revision loaded')
    if doc.kind == 'operating_context':
        profile = index.one('robot_profile', robot_id=doc.value.get('robot_id'),
                            profile_revision=doc.value.get('profile_revision'))
        zones = index.by_kind['semantic_zones']
        if len(zones) > 1:
            raise ValueError('Multiple semantic-zone datasets loaded')
        report.extend(RobotOperatingContextValidator(STRUCTURE).check(
            doc.value, profile=profile.value if profile else None,
            semantic_zones=zones[0].value if zones else None))
        if profile is None:
            report.add('reference', Severity.UNKNOWN.value, 'GUI.PROFILE_UNLOADED',
                       'No matching profile for operating context')
    if doc.kind == 'verification_policy':
        tasks = [t for t in index.by_kind['task'] if t.value.get('verification_policy_ref') == {
            'policy_id': doc.value['policy_id'], 'policy_revision': doc.value['policy_revision']}]
        if not tasks:
            report.add('reference', Severity.UNKNOWN.value, 'GUI.POLICY_UNREFERENCED',
                       'No loaded task references this exact policy revision', blocking=True)
        for task in tasks:
            companion = index.for_task(task.value)
            report.extend(VerificationPolicyValidator(STRUCTURE).check(doc.value, task.value,
                                                                        rules=companion['rules']))
    if doc.kind == 'spatial_registration':
        resources = {x.value['environment_id']: x.value for x in index.by_kind['environment_resource']}
        zones = index.by_kind['semantic_zones']
        if len(zones) > 1:
            raise ValueError('Multiple semantic-zone datasets loaded')
        report.extend(SpatialRegistrationValidator(STRUCTURE).check(
            doc.value, resources=resources, bim_context=zones[0].value.get('bim_context') if zones else None))
    if doc.kind == 'semantic_zones' and index.by_kind['environment_resource']:
        resources = {x.value['environment_id']: x.value for x in index.by_kind['environment_resource']}
        report.extend(SemanticEnvironmentValidator(STRUCTURE).check(
            doc.value, resources, registrations=index.registrations()))
    if doc.kind == 'environment_resource' and index.by_kind['semantic_zones']:
        zones = index.by_kind['semantic_zones']
        if len(zones) > 1:
            raise ValueError('Multiple semantic-zone datasets loaded')
        resources = {x.value['environment_id']: x.value for x in index.by_kind['environment_resource']}
        report.extend(SemanticEnvironmentValidator(STRUCTURE).check(
            zones[0].value, resources, registrations=index.registrations()))
    if doc.kind == 'evidence_record':
        tasks = index.matches('task', task_id=doc.value.get('task_id'),
                              task_revision=doc.value.get('task_revision'))
        if len(tasks) != 1:
            report.add('reference', Severity.ERROR.value, 'GUI.EVIDENCE_TASK_MISSING',
                       'Evidence must identify one loaded task revision', blocking=True)
        elif doc.value.get('robot_id') != tasks[0].value.get('robot_id'):
            report.add('reference', Severity.ERROR.value, 'GUI.EVIDENCE_ROBOT_MISMATCH',
                       'Evidence belongs to another robot', blocking=True)
    if doc.kind == 'command':
        tasks = index.matches('task', task_id=doc.value.get('task_id'), task_revision=doc.value.get('task_revision'))
        if len(tasks) != 1:
            report.add('reference', Severity.ERROR.value, 'GUI.COMMAND_TASK_MISSING',
                       'Command does not identify one loaded task revision', blocking=True)
        elif tasks[0].value.get('robot_id') != doc.value.get('robot_id'):
            report.add('reference', Severity.ERROR.value, 'GUI.COMMAND_ROBOT_MISMATCH',
                       'Command robot_id differs from the referenced task', blocking=True)
    if doc.kind == 'composite_execution':
        from backbone_contracts.validation.composite_task_validator import CompositeExecutionValidator
        parent = index.one('task', task_id=doc.value.get('task_id'),
                           task_revision=doc.value.get('task_revision'))
        if parent is None:
            report.add('reference', Severity.ERROR.value, 'GUI.BINDING_TASK_MISSING',
                       'Parent composite task revision not loaded', blocking=True)
        else:
            report.extend(CompositeExecutionValidator(STRUCTURE).check(parent.value, doc.value))
    if doc.kind == 'feedback':
        task = index.matches('task', task_id=doc.value.get('task_id'), task_revision=doc.value.get('task_revision'))
        if len(task) != 1:
            report.add('reference', Severity.ERROR.value, 'GUI.FEEDBACK_TASK_MISSING',
                       f'Feedback must bind to one loaded task revision; found {len(task)}', blocking=True)
        elif task[0].value.get('robot_id') != doc.value.get('robot_id'):
            report.add('reference', Severity.ERROR.value, 'GUI.FEEDBACK_ROBOT_MISMATCH',
                       'Feedback robot_id differs from the referenced task', blocking=True)
        if not doc.value.get('execution_id'):
            report.add('reference', Severity.ERROR.value, 'GUI.FEEDBACK_EXECUTION_MISSING',
                       'Feedback must refer to a concrete execution_id', blocking=True)
        if (len(task) == 1 and task[0].value.get('task_type') == 'inspection' and
                doc.value.get('stage') == 'acquiring_data' and
                'source_ref' in doc.value.get('data', {})):
            from backbone_contracts.validation.inspection_feedback_links import inspection_feedback_problems
            companion = index.for_task(task[0].value)
            related = [item.value for item in index.by_kind['feedback']
                       if all(item.value.get(key) == doc.value.get(key) for key in
                              ('task_id', 'task_revision', 'robot_id', 'execution_id'))]
            for message in inspection_feedback_problems(task[0].value, related,
                                                       capabilities=companion['capabilities']):
                report.add('reference', Severity.ERROR.value, 'GUI.INSPECTION_INPUT',
                           message, blocking=True)
    if doc.kind == 'review':
        tasks = index.matches('task', task_id=doc.value.get('task_id'), task_revision=doc.value.get('task_revision'))
        if len(tasks) != 1:
            report.add('reference', Severity.ERROR.value, 'GUI.REVIEW_TASK_MISSING',
                       'Review does not identify one loaded task revision', blocking=True)
        elif tasks[0].value.get('verification_policy_ref') != {
                'policy_id': doc.value.get('policy_id'), 'policy_revision': doc.value.get('policy_revision')}:
            report.add('reference', Severity.ERROR.value, 'GUI.REVIEW_POLICY_MISMATCH',
                       'Review policy does not match its task', blocking=True)
    if doc.kind == 'observation':
        tasks = index.matches('task', task_id=doc.value.get('task_id'), task_revision=doc.value.get('task_revision'))
        if len(tasks) != 1 or doc.value.get('robot_id') != tasks[0].value.get('robot_id'):
            report.add('reference', Severity.ERROR.value, 'GUI.OBSERVATION_TASK_MISSING',
                       'Untrusted observation must bind to one task revision and robot', blocking=True)
    return report


def _workspace_reference_links(index: DocumentIndex) -> list[dict[str, Any]]:
    """Visualize declared reference fields; this is not another validator.

    Unversioned robot/zone references are contextual, not proof of revision binding.
    Only supported task references are marked editable by the offline GUI.
    """
    links: list[dict[str, Any]] = []

    def append(source: WorkspaceDocument, path: list[Any], target_kind: str,
               identity: dict[str, Any], *, writable: bool = False,
               scope: str = 'CONTRACT', contextual: bool = False,
               external: bool = False) -> None:
        if not identity or any(value is None or value == '' for value in identity.values()):
            return
        if target_kind == 'semantic_zones':
            category = 'topology' if 'topology_ref' in identity else 'zones'
            ref_id = identity.get('topology_ref', identity.get('zone_ref'))
            matches = [doc for doc in index.by_kind[target_kind]
                       if isinstance(doc.value.get(category), dict)
                       and type(ref_id) is str and ref_id in doc.value[category]]
        else:
            matches = ([] if external else [doc for doc in index.by_kind[target_kind]
                       if all(type(doc.value.get(key)) is type(value) and doc.value.get(key) == value
                              for key, value in identity.items())])
        status = ('EXTERNAL' if external else 'MISSING' if not matches else
                  'AMBIGUOUS' if len(matches) > 1 else
                  'CONTEXTUAL' if contextual else 'RESOLVED')
        # Nearby imported instances are suggestions only: never substitute an
        # unversioned or mismatching candidate for the exact referenced identity.
        candidates = []
        if status in ('MISSING', 'AMBIGUOUS'):
            for candidate in index.by_kind[target_kind]:
                if target_kind == 'semantic_zones':
                    found = any(key in candidate.value.get(group, {})
                                for group, key in (("zones", identity.get('zone_ref')),
                                                   ("topology", identity.get('topology_ref')))
                                if isinstance(key, str))
                    if found:
                        candidates.append({'id': candidate.file_id, 'path': candidate.path,
                                           'identity': {'revision': candidate.value.get('revision')},
                                           'exact': candidate in matches})
                else:
                    matching_keys = [key for key, value in identity.items()
                                     if type(candidate.value.get(key)) is type(value)
                                     and candidate.value.get(key) == value]
                    if matching_keys or len(index.by_kind[target_kind]) <= 5:
                        candidates.append({'id': candidate.file_id, 'path': candidate.path,
                                           'identity': {key: candidate.value.get(key) for key in identity},
                                           'exact': candidate in matches})
                if len(candidates) >= 8:
                    break
        links.append({'source': source.file_id,
                      'relation': '.'.join(str(part) for part in path),
                      'path': path, 'target_kind': target_kind,
                      'identity': identity, 'scope': scope,
                      'writable': writable and not external,
                      'target': matches[0].file_id if len(matches) == 1 else None,
                      'status': status, 'candidates': candidates})

    for doc in index.by_kind['task']:
        task = doc.value
        append(doc, ['robot_id'], 'robot_profile', {'robot_id': task.get('robot_id')},
               contextual=True)
        policy_ref = task.get('verification_policy_ref')
        if isinstance(policy_ref, dict):
            append(doc, ['verification_policy_ref'], 'verification_policy',
                   {'policy_id': policy_ref.get('policy_id'),
                    'policy_revision': policy_ref.get('policy_revision')}, writable=True)
        append(doc, ['issue_policy_set_id'], 'issue_policies',
               {'policy_set_id': task.get('issue_policy_set_id')}, writable=True)

        def task_fields(value: Any, path: list[Any], depth: int = 0) -> None:
            if depth > 14 or len(links) > 2500:
                return
            if isinstance(value, dict):
                for key, child in value.items():
                    field_path = path + [key]
                    if key in ('zone_ref', 'goal_zone_ref', 'target_zone_ref') and isinstance(child, str):
                        append(doc, field_path, 'semantic_zones', {'zone_ref': child},
                               writable=True, contextual=True)
                    elif key in ('verification_rule_id', 'navigation_verification_rule_id') and isinstance(child, str):
                        append(doc, field_path, 'verification_rule',
                               {'verification_rule_id': child}, writable=True)
                    elif isinstance(child, (dict, list)) and key != 'verification_policy_ref':
                        task_fields(child, field_path, depth + 1)
            elif isinstance(value, list):
                for idx, child in enumerate(value):
                    if isinstance(child, (dict, list)):
                        task_fields(child, path + [idx], depth + 1)

        task_fields(task, [])

    for kind in ('capabilities', 'operating_context'):
        for doc in index.by_kind[kind]:
            append(doc, ['robot_id', 'profile_revision'], 'robot_profile',
                   {'robot_id': doc.value.get('robot_id'),
                    'profile_revision': doc.value.get('profile_revision')})
    for doc in index.by_kind['operating_context']:
        for field, identity_name in (('authorized_zone_refs', 'zone_ref'),
                                     ('allowed_room_refs', 'topology_ref')):
            values = doc.value.get(field)
            if isinstance(values, list):
                for i, value in enumerate(values):
                    if isinstance(value, str):
                        append(doc, [field, i], 'semantic_zones',
                               {identity_name: value}, contextual=True)
    for doc in index.by_kind['robot_state']:
        append(doc, ['robot_id', 'profile_revision'], 'robot_profile',
               {'robot_id': doc.value.get('robot_id'),
                'profile_revision': doc.value.get('profile_revision')})
    for doc in index.by_kind['environment_resource']:
        refs = doc.value.get('topology_refs')
        if isinstance(refs, list):
            for i, value in enumerate(refs):
                if isinstance(value, str):
                    append(doc, ['topology_refs', i], 'semantic_zones',
                           {'topology_ref': value}, contextual=True)

    for doc in index.by_kind['semantic_zones']:
        zones = doc.value.get('zones')
        if not isinstance(zones, dict):
            continue
        for zone_id, zone in zones.items():
            if not isinstance(zone, dict):
                continue
            ref = zone.get('geometry_resource_ref')
            if isinstance(ref, dict) and ref.get('resource_type') == 'environment_resource':
                append(doc, ['zones', zone_id, 'geometry_resource_ref'],
                       'environment_resource',
                       {'environment_id': ref.get('resource_id'),
                        'revision': ref.get('resource_revision')})

    for doc in index.by_kind['spatial_registration']:
        for endpoint in ('source', 'target'):
            ref = doc.value.get(endpoint)
            if not isinstance(ref, dict):
                continue
            if ref.get('resource_type') == 'environment_resource':
                append(doc, [endpoint], 'environment_resource',
                       {'environment_id': ref.get('resource_id'),
                        'revision': ref.get('resource_revision')})
            elif ref.get('resource_type') == 'bim_model':
                append(doc, [endpoint], 'bim_model',
                       {'resource_id': ref.get('resource_id'),
                        'resource_revision': ref.get('resource_revision')}, external=True)

    for kind in ('feedback', 'command', 'review', 'observation', 'evidence_record',
                 'evidence_binding', 'execution_binding', 'child_outcome'):
        for doc in index.by_kind[kind]:
            append(doc, ['task_id', 'task_revision'], 'task',
                   {'task_id': doc.value.get('task_id'),
                    'task_revision': doc.value.get('task_revision')}, scope='EXECUTION')
    return links


def reference_workspace(raw_documents: Any) -> dict[str, Any]:
    """Resolve declared workspace links for the graph without running validators.

    The graph is an editor aid. Only /api/validate can assess contract validity.
    """
    documents = parse_workspace(raw_documents)
    return {'links': _workspace_reference_links(DocumentIndex(documents))}



def validate_asset_bundle(raw_documents: Any, root: Path) -> dict[str, Any]:
    """Optional presence check using the existing semantic environment validator.

    Only the caller-supplied temporary bundle is inspected. Presence is not map
    validity, registration, trusted provenance, or authorization for navigation.
    """
    index = DocumentIndex(parse_workspace(raw_documents))
    zones = index.by_kind['semantic_zones']
    if len(zones) != 1 or not index.by_kind['environment_resource']:
        raise ValueError('Load one semantic_zones and at least one environment_resource JSON first')
    resources = {}
    for doc in index.by_kind['environment_resource']:
        identity = doc.value.get('environment_id')
        if not isinstance(identity, str) or identity in resources:
            raise ValueError('Missing or duplicate environment_resource identity')
        resources[identity] = doc.value
    report = SemanticEnvironmentValidator().check(
        zones[0].value, resources, root=root, registrations=index.registrations())
    assets = []
    for resource_id, resource in resources.items():
        entries = resource.get('assets')
        if not isinstance(entries, dict):
            continue  # Schema findings above describe malformed resource data.
        for asset_id, asset in entries.items():
            uri = asset.get('uri') if isinstance(asset, dict) else None
            # Invalid paths must not be dereferenced, even for existence checks.
            safe = isinstance(uri, str) and _safe_uri(uri)
            status = ('INVALID_URI' if not safe else
                      'PRESENT' if (root / uri).is_file() else 'MISSING')
            assets.append({'environment_id': resource_id, 'asset_id': asset_id,
                           'uri': uri, 'status': status})
    return {'assessment': _combine(report), 'assets': assets,
            'scope': 'UPLOADED_ASSET_PRESENCE_ONLY_NOT_REGISTRATION',
            'warning': 'PRESENT only means the named file is in this uploaded ZIP; not that maps, frames or robot registration are verified.'}

def _validate_workspace_uncached(raw_documents: Any, file_id: str | None = None) -> dict[str, Any]:
    documents = parse_workspace(raw_documents)
    index = DocumentIndex(documents)
    if file_id is not None and (not isinstance(file_id, str) or file_id not in index.by_id):
        raise ValueError('Selected document not loaded')
    counts = Counter()
    for doc in documents:
        # Check duplicate identities against the whole loaded context, including
        # documents that are not themselves being validated in selected mode.
        if isinstance(doc.value, dict) and doc.kind in CONTRACT_TYPES:
            model, identity, revision, _fixed = CONTRACT_TYPES[doc.kind]
            key = (doc.kind, doc.value.get(identity) if identity else 'singleton',
                   doc.value.get(revision) if revision else None)
            counts[key] += 1
    reports = []
    for doc in documents:
        if file_id is not None and doc.file_id != file_id:
            continue
        report = _schema_report(doc)
        schema_ok = report.valid
        findings = [f.to_dict() for f in report.findings]
        if schema_ok:
            try:
                local = _local_report(doc, index)
                findings.extend(f.to_dict() for f in local.findings if f.to_dict() not in findings)
            except (ValueError, TypeError, KeyError) as exc:
                findings.append(_issue('GUI.LOCAL_CHECK_ERROR', str(exc)))
            try:
                cross = _cross_report(doc, index)
                findings.extend(f.to_dict() for f in cross.findings)
            except (ValueError, TypeError, KeyError) as exc:
                findings.append(_issue('GUI.REFERENCE_AMBIGUOUS', str(exc)))
        # Never let conflicting immutable identities silently share a workspace.
        if isinstance(doc.value, dict) and doc.kind in CONTRACT_TYPES:
            _, identity, revision, _ = CONTRACT_TYPES[doc.kind]
            key = (doc.kind, doc.value.get(identity) if identity else 'singleton',
                   doc.value.get(revision) if revision else None)
            if counts[key] > 1:
                findings.append(_issue('GUI.DUPLICATE_IDENTITY',
                    f'Loaded {counts[key]} documents with the same {doc.kind} identity/revision'))
        reports.append({'id': doc.file_id, 'path': doc.path, 'kind': doc.kind,
                        'schema_valid': schema_ok, 'report': _report(findings)})
    all_findings = [f for item in reports for f in item['report']['findings']]
    links = _workspace_reference_links(index)
    if file_id is not None:
        links = [link for link in links if link['source'] == file_id]
    return {'summary': {'documents': len(reports),
                        'valid': sum(1 for item in reports if item['report']['decision'] == 'VALID'),
                        'review_required': sum(1 for item in reports if item['report']['decision'] == 'REVIEW_REQUIRED'),
                        'rejected': sum(1 for item in reports if item['report']['decision'] == 'REJECTED'),
                        'findings': len(all_findings),
                        'scope': ('OFFLINE_SELECTED_DOCUMENT_NOT_RUNTIME_ADMISSION' if file_id is not None
                                  else 'OFFLINE_NOT_RUNTIME_ADMISSION')},
            'documents': reports, 'links': links}


@lru_cache(maxsize=8)
def _validated_workspace_cached(payload: str) -> dict[str, Any]:
    """Cache exact offline snapshots only; never cache runtime admission/trust."""
    return _validate_workspace_uncached(json.loads(payload))


def validate_workspace(raw_documents: Any) -> dict[str, Any]:
    if not isinstance(raw_documents, list):
        raise ValueError('Workspace documents must be a list')
    if len(raw_documents) > MAX_DOCUMENTS:
        raise ValueError('Workspace exceeds document limit')
    # Include raw bytes/text and explicit kind: any edit invalidates the cache.
    key = json.dumps(raw_documents, ensure_ascii=False, sort_keys=True,
                     separators=(',', ':'), allow_nan=False)
    return deepcopy(_validated_workspace_cached(key))


def validate_document(raw_documents: Any, file_id: str) -> dict[str, Any]:
    """Validate one draft using the loaded workspace as L2 reference context.

    Uses the same Backbone schema, local and cross-file validators as the
    workspace check. Other documents are not silently marked VALID.
    """
    return _validate_workspace_uncached(raw_documents, file_id=file_id)


def _selected(index: DocumentIndex, file_id: str) -> WorkspaceDocument:
    doc = index.by_id.get(file_id)
    if doc is None:
        raise ValueError('Selected document not loaded')
    if doc.parse_error or not isinstance(doc.value, dict):
        raise ValueError('Selected document must be valid JSON object')
    return doc


def resolve_document(raw_documents: Any, file_id: str, mode: str = 'ASSISTED',
                     include_optional: bool = False) -> dict[str, Any]:
    index = DocumentIndex(parse_workspace(raw_documents))
    doc = _selected(index, file_id)
    if doc.kind not in CONTRACT_TYPES and doc.kind != 'robot_state':
        raise ValueError('This document family is not registered for resolution')
    if mode not in ('STRICT', 'ASSISTED', 'FLEXIBLE'):
        raise ValueError('Unregistered resolution mode')
    matching_selections = [d for d in index.by_kind['resolution_selection']
                           if d.value.get('document_type') == doc.kind]
    if len(matching_selections) > 1:
        raise ValueError('Multiple resolution policy selections for this document family')
    selection = PolicySelection(mode, document_type=doc.kind)
    if matching_selections:
        with TemporaryDirectory(prefix='backbone_gui_') as tmp:
            path = Path(tmp) / 'selection.yaml'
            path.write_text(yaml.safe_dump(matching_selections[0].value), encoding='utf-8')
            selection = load_policy_selection(path)
        if selection.default_mode != mode:
            raise ValueError('Selected mode differs from loaded policy-selection default')
    matching_rules = [d for d in index.by_kind['resolution_rules']
                      if d.value.get('document_type') == doc.kind]
    custom_rules = None
    if matching_rules:
        # Only reviewed paths/actions/providers from the original contract API.
        combined = dict(load_all_rules(doc.kind).rules)
        seen = set()
        with TemporaryDirectory(prefix='backbone_gui_') as tmp:
            for i, rules_doc in enumerate(matching_rules):
                path = Path(tmp) / f'rules_{i}.yaml'
                path.write_text(yaml.safe_dump(rules_doc.value), encoding='utf-8')
                loaded = load_rules(path, document_type=doc.kind)
                if seen.intersection(loaded.rules):
                    raise ValueError('Conflicting resolution-rule overrides for the same field')
                seen.update(loaded.rules)
                combined.update(loaded.rules)
        custom_rules = ResolutionRules(combined, doc.kind, get_contract(doc.kind).schema_name)
    context = None
    if doc.kind != 'robot_state':
        context = {key: value for key, value in index.for_task(doc.value).items()
                   if key in ('profile', 'capabilities', 'zones', 'resources') and value is not None} if doc.kind == 'task' else None
    arguments = {'document_type': doc.kind, 'policy_selection': selection, 'schemas': SCHEMAS}
    if custom_rules is not None:
        arguments['rules'] = custom_rules
    resolver = ResolutionEngine(**arguments)
    result = resolver.resolve(doc.value, context=context,
                              include_optional=include_optional).to_dict()
    # Expose only approved source bindings, not an arbitrary registry search.
    sources = TrustedSources(document_type=doc.kind).bindings
    return {'file_id': file_id, 'document_type': doc.kind,
            'resolution': result,
            'source_options': [{'id': sid, 'method': method, 'path': path}
                               for sid, (method, path) in sources.items()],
            'applied': False,
            'warning': 'Candidate is NOT saved or admitted. Review and explicitly apply it in the editor.'}


def evaluate_task(raw_documents: Any, file_id: str, *, execution_id: str,
                  started_at: str, evaluated_at: str, max_feedback_age_s: float) -> dict[str, Any]:
    index = DocumentIndex(parse_workspace(raw_documents))
    doc = _selected(index, file_id)
    if doc.kind != 'task':
        raise ValueError('Select a task contract for outcome evaluation')
    task = doc.value
    if not isinstance(execution_id, str) or not execution_id:
        raise ValueError('Explicit execution_id required')
    if not isinstance(started_at, str) or not started_at or not isinstance(evaluated_at, str) or not evaluated_at:
        raise ValueError('Execution start/evaluation timestamps required (RFC3339)')
    # Orphan feedback is a hard error. Feedback for another *loaded* task
    # is not evidence for this run and must not invalidate an unrelated run.
    uploaded_feedback = index.by_kind['feedback']
    orphan_feedback = []
    unrelated_runs = []
    feedback = []
    for linked in uploaded_feedback:
        data = linked.value
        tasks = index.matches('task', task_id=data.get('task_id'),
                              task_revision=data.get('task_revision'))
        if len(tasks) != 1 or tasks[0].value.get('robot_id') != data.get('robot_id'):
            orphan_feedback.append(linked.path)
            continue
        if (data.get('task_id'), data.get('task_revision')) != (
                task['task_id'], task['task_revision']):
            unrelated_runs.append(linked.path)
            continue
        if data.get('execution_id') != execution_id:
            raise ValueError('Feedback for selected task belongs to another execution: ' + linked.path)
        feedback.append(data)
    if orphan_feedback:
        raise ValueError('Unrelated feedback without a matching task/robot: ' +
                         ', '.join(orphan_feedback[:8]))

    matched_observations = []
    matched_records = []
    matched_bindings = [item.value for item in index.by_kind['evidence_binding']]
    matched_reviews = []
    bad_related = []
    for kind, matched in (('observation', matched_observations),
                          ('evidence_record', matched_records), ('review', matched_reviews)):
        for linked in index.by_kind[kind]:
            obj = linked.value
            tasks = index.matches('task', task_id=obj.get('task_id'),
                                  task_revision=obj.get('task_revision'))
            if len(tasks) != 1 or (obj.get('robot_id') is not None and
                                   tasks[0].value.get('robot_id') != obj.get('robot_id')):
                bad_related.append(linked.path)
            elif (obj.get('task_id'), obj.get('task_revision')) == (
                    task['task_id'], task['task_revision']):
                if obj.get('execution_id') != execution_id:
                    bad_related.append(linked.path)
                else:
                    matched.append(obj)
    if bad_related:
        raise ValueError('Unrelated or cross-execution review/observation/evidence: ' +
                         ', '.join(bad_related[:8]))
    companions = index.for_task(task)
    report = TaskContractValidator(STRUCTURE).check(task, children=index.children() if task.get('task_type') == 'composite' else None,
                                                         registrations=index.registrations(), **companions)
    if not report.valid:
        return {'outcome': 'CONTRACT_INCONSISTENT', 'contract': report.to_dict(),
                'runtime_admission': 'NOT_ASSESSED', 'evidence_trust': 'NONE'}
    # Observations/reviews are uploaded declarations, NOT proof of authentication.
    # Leave all trust and actor authority empty even when JSON contains a name/ID.
    result = TaskOutcomeEvaluator().evaluate(
        task, feedback, execution_id=execution_id,
        started_at=started_at, evaluated_at=evaluated_at,
        max_feedback_age_s=max_feedback_age_s,
        observations=matched_observations, evidence_records=matched_records,
        evidence_bindings=matched_bindings, reviews=matched_reviews,
        trusted_evidence_ids=frozenset(), trusted_review_ids=frozenset(),
        authorized_review_actors=frozenset(), authorized_receipt_actors=frozenset(),
        children=index.children() if task.get('task_type') == 'composite' else None,
        execution_bindings=(lambda doc: doc.value if doc else None)(
            index.one('composite_execution', task_id=task['task_id'],
                      task_revision=task['task_revision'], execution_id=execution_id))
            if task.get('task_type') == 'composite' else None,
        **companions)
    return {'evaluation': result, 'task_id': task['task_id'],
            'execution_id': execution_id, 'feedback_count': len(feedback),
            'evidence_record_count': len(matched_records),
            'evidence_binding_count': len(matched_bindings),
            'other_task_feedback_excluded': unrelated_runs,
            'evidence_trust': 'NONE', 'runtime_admission': 'NOT_ASSESSED',
            'warning': 'Offline only. Uploaded records cannot authenticate themselves or authorize motion.'}


def check_command(raw_documents: Any, file_id: str, *, current_state: str,
                  now: str, max_age_s: float, robot_state_id: str | None = None,
                  max_state_age_s: float = 5.0) -> dict[str, Any]:
    """Preview command against an exact task and optionally one imported snapshot.

    The imported state is not trusted telemetry; this function never dispatches.
    """
    index = DocumentIndex(parse_workspace(raw_documents))
    command_doc = _selected(index, file_id)
    if command_doc.kind != 'command':
        raise ValueError('Select a command document')
    command = command_doc.value
    matches = index.matches('task', task_id=command.get('task_id'),
                            task_revision=command.get('task_revision'))
    if len(matches) != 1:
        raise ValueError('Command must reference exactly one loaded task revision')
    task = matches[0].value
    state = None
    if robot_state_id:
        state_doc = _selected(index, robot_state_id)
        if state_doc.kind != 'robot_state':
            raise ValueError('Selected robot snapshot must be a robot_state document')
        state = state_doc.value
    result = TaskCommandValidator().check(
        command, task, execution_id=command.get('execution_id'),
        current_state=current_state, now=now, max_age_s=max_age_s,
        robot_state=state, max_state_age_s=max_state_age_s)
    return {'command_file_id': file_id, 'task_file_id': matches[0].file_id,
            'robot_state_file_id': robot_state_id or None, 'assessment': result,
            'warning': 'Offline, imported JSON is not authenticated robot telemetry. '
                       'An eligible command still needs executor checks and local safety.'}


@lru_cache(maxsize=1)
def project_version() -> str:
    """Use the source tree package metadata as the single version authority."""
    metadata = (Path(__file__).resolve().parents[1] / 'pyproject.toml').read_text(encoding='utf-8')
    project = metadata.split('[project]', 1)[1].split('\n[', 1)[0]
    for line in project.splitlines():
        if line.strip().startswith('version = '):
            return line.split('"', 2)[1]
    raise ValueError('Missing [project] version in pyproject.toml')


def api_meta() -> dict[str, Any]:
    return {'kinds': list(KINDS), 'schema_by_kind': SCHEMA_BY_KIND,
            'resolution_modes': ['STRICT', 'ASSISTED', 'FLEXIBLE'],
            'version': project_version(), 'execution': 'OFFLINE_READ_ONLY'}
