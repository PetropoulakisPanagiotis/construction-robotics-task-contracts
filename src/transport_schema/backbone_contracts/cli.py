"""Single offline command-line entry point for implemented Backbone contracts.

Contract handlers are registered explicitly; naming a future contract does not
create a validator, resolver, storage workflow, or task admission permission.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from .cli_contracts import CONTRACT_HANDLERS, CliResult
from .creation import IdentityService
from .errors import ContractError
from .storage.contract_catalog import ContractCatalog, CONTRACT_TYPES
from .storage.json_codec import strict_json_loads, strict_json_value_loads


# GENERIC CLI: register only implemented contract handlers and their commands. #
# Example: backbone-contract validate robot_state state.json.                  #
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='backbone-contract',
        description='Offline Backbone information-contract tools (no robot actuation)',
    )
    sub = parser.add_subparsers(dest='command', required=True)
    supported = tuple(sorted(CONTRACT_HANDLERS))

    # Document commands explicitly select a registered contract family. #
    for command, help_text in (
        ('validate', 'Validate an implemented contract document'),
        ('resolve', 'Propose authorized domain reference candidates without modifying the document'),
        ('resolve-fields', 'Run reviewed field resolution rules with optional policy selection'),
        ('get', 'Read a field from an offline contract document'),
        ('set', 'Validate and atomically edit an offline contract document'),
        ('delete', 'Delete a field from an offline contract document'),
        ('register', 'Register an immutable offline contract revision'),
        ('patch', 'Apply an atomic validated JSON Patch (RFC 6902 subset)'),
        ('save', 'Validate and save an offline document to a separate path'),
        ('snapshot', 'Save a digest-checked backup of an offline document'),
        ('snapshots', 'List local snapshots for an offline document'),
        ('restore', 'Validate and restore a local snapshot of an offline document'),
    ):
        p = sub.add_parser(command, help=help_text)
        families = p.add_subparsers(
            dest='contract_type',
            required=True,
            metavar='CONTRACT_TYPE',
        )

        for contract_type in supported:
            if command == 'register' and contract_type == 'robot_state':
                continue
            # Family-specific switches must not leak into another contract. #
            family = families.add_parser(
                contract_type,
                help=f'{contract_type} (implemented)',
            )
            family.add_argument('path', type=Path)

            if command == 'get':
                family.add_argument('field')
                family.add_argument('--json', action='store_true')
            elif command == 'save':
                family.add_argument('output', type=Path)
                family.add_argument('--overwrite', action='store_true')
            elif command == 'restore':
                family.add_argument('snapshot_id')
                family.add_argument('--output', type=Path)
            elif command == 'register':
                family.add_argument('--registry-root', type=Path, required=True)
            elif command == 'set':
                family.add_argument('field')
                family.add_argument('value')
                formats = family.add_mutually_exclusive_group()
                formats.add_argument('--string', action='store_true')
                formats.add_argument('--json', action='store_true')
                family.add_argument('--create', action='store_true')
                family.add_argument('--output', type=Path)

            CONTRACT_HANDLERS[contract_type].add_arguments(command, family)

    # Read an exact immutable registry revision; never select 'latest'. #
    p = sub.add_parser('show', help='Read a registered offline contract revision')
    p.add_argument('contract_type', choices=sorted(CONTRACT_TYPES))
    p.add_argument('identity')
    p.add_argument('revision')
    p.add_argument('--registry-root', type=Path, required=True)

    p = sub.add_parser('list-revisions', help='List registered revisions for a contract identity')
    p.add_argument('contract_type', choices=sorted(CONTRACT_TYPES))
    p.add_argument('identity')
    p.add_argument('--registry-root', type=Path, required=True)

    p = sub.add_parser('list-registered', help='List offline registry identities by family')
    p.add_argument('contract_type', choices=sorted(CONTRACT_TYPES))
    p.add_argument('--registry-root', type=Path, required=True)

    p = sub.add_parser('contract-types', help='List implemented offline contract models')

    p = sub.add_parser('resolution-config', help='Inspect reviewed resolution rules/sources for a family')
    p.add_argument('contract_type', choices=sorted(CONTRACT_HANDLERS))

    p = sub.add_parser('validation-config', help='Inspect domain validation requirements')
    p.add_argument('contract_type', choices=sorted(CONTRACT_TYPES))

    p = sub.add_parser('schema', help='Inspect a packaged domain JSON Schema')
    p.add_argument('contract_type', choices=sorted(CONTRACT_TYPES))

    p = sub.add_parser('instances', help='Validate JSON instances in a directory using one contract family')
    p.add_argument('contract_type', choices=sorted(CONTRACT_HANDLERS))
    p.add_argument('directory', type=Path)
    p.add_argument('--recursive', action='store_true')

    p = sub.add_parser('examples', help='List, show or copy packaged example documents')
    ex = p.add_subparsers(dest='example_command', required=True)
    entry = ex.add_parser('list')
    entry.add_argument('--family')
    entry = ex.add_parser('show')
    entry.add_argument('name')
    entry = ex.add_parser('copy')
    entry.add_argument('name')
    entry.add_argument('output', type=Path)

    p = sub.add_parser('init', help='Create a new offline draft from a packaged example')
    p.add_argument('contract_type', choices=sorted(CONTRACT_HANDLERS))
    p.add_argument('output', type=Path)
    p.add_argument('--example', required=True)

    p = sub.add_parser('draft', help='Syntax-only JSON editing for unsupported document families')
    from .cli_contracts.drafts import add_draft_parsers
    add_draft_parsers(p)

    p = sub.add_parser('assess-task', help='Offline conservative task screening; never APPROVED')
    p.add_argument('path', type=Path)
    for name in ('profile', 'capabilities', 'operating-context', 'zones',
                 'resources-dir', 'rule'):
        p.add_argument('--' + name, dest=name.replace('-', '_'), type=Path, required=True)

    p = sub.add_parser('verify-phase', help='Offline verification preview (unauthenticated evidence is UNKNOWN)')
    p.add_argument('path', type=Path, help='Verification-rule JSON')
    p.add_argument('--capabilities', type=Path, required=True)
    p.add_argument('--expected', type=Path, required=True)
    p.add_argument('--observations', type=Path, required=True)
    p.add_argument('--phase', required=True)
    for name in ('task-id', 'task-revision', 'execution-id', 'robot-id'):
        p.add_argument('--' + name, dest=name.replace('-', '_'), required=True)
    p.add_argument('--now', required=True, help='ISO timestamp with timezone')
    p.add_argument('--max-age', type=float, required=True)

    # Offline task layer: evidence trust cannot be asserted by this CLI. #
    p = sub.add_parser('check-task', help='Validate task and supplied cross-file contracts')
    p.add_argument('path', type=Path)
    p.add_argument('--children-dir', type=Path)
    p.add_argument('--verification-policies-dir', type=Path)
    for name in ('profile', 'capabilities', 'zones', 'resources-dir',
                 'rules-dir', 'issue-policies', 'verification-policy', 'operating-context'):
        p.add_argument('--' + name, dest=name.replace('-', '_'), type=Path)

    p = sub.add_parser('evaluate-task', help='Check task + feedback + verification; never authenticate evidence offline')
    p.add_argument('path', type=Path)
    p.add_argument('--feedback', type=Path, help='Feedback JSON array (or use --registry-root)')
    p.add_argument('--registry-root', type=Path, help='Read immutable events for this execution from ContractCatalog')
    p.add_argument('--execution-id', required=True)
    p.add_argument('--started-at', required=True)
    p.add_argument('--evaluated-at', required=True)
    p.add_argument('--max-feedback-age', type=float, required=True)
    p.add_argument('--observations', type=Path, help='Untrusted JSON observations for diagnostic comparison only')
    p.add_argument('--evidence-records', type=Path, help='Registered EvidenceRecord array; untrusted offline')
    p.add_argument('--evidence-bindings', type=Path, help='Explicit event-to-check binding array; untrusted offline')
    p.add_argument('--reviews', type=Path, help='Untrusted JSON review records; never authenticated offline')
    p.add_argument('--execution-bindings', type=Path, help='Coordinator-owned step-to-attempt bindings')
    p.add_argument('--child-outcomes', type=Path, help='Untrusted child results, diagnostic only; never physical proof')
    p.add_argument('--children-dir', type=Path)
    p.add_argument('--verification-policies-dir', type=Path)
    for name in ('profile', 'capabilities', 'zones', 'resources-dir',
                 'rules-dir', 'issue-policies', 'verification-policy', 'operating-context'):
        p.add_argument('--' + name, dest=name.replace('-', '_'), type=Path)

    p = sub.add_parser('check-command', help='Validate command identity/state/freshness; do not execute')
    p.add_argument('path', type=Path)
    p.add_argument('--task', type=Path, required=True)
    p.add_argument('--execution-id', required=True)
    p.add_argument('--current-state', choices=('READY', 'RUNNING', 'PAUSED'), required=True)
    p.add_argument('--now', required=True)
    p.add_argument('--max-age', type=float, required=True)
    p.add_argument('--known-commands', type=Path)
    p.add_argument('--robot-state', type=Path, help='Latest observed robot state before command (offline, unauthenticated)')
    p.add_argument('--max-state-age', type=float, default=5.0, help='Maximum snapshot/observation age in seconds')
    p.add_argument('--parent-task', type=Path)
    p.add_argument('--parent-bindings', type=Path)
    p.add_argument('--step-id')

    p = sub.add_parser('check-composite-execution', help='Check parent and child execution bindings offline')
    p.add_argument('task', type=Path)
    p.add_argument('bindings', type=Path)
    p.add_argument('--started-at')
    p.add_argument('--evaluated-at')

    # Full bundle checks are offline-only; not a task admission command. #
    p = sub.add_parser('validate-bundle', help='Validate an offline integrated contract fixture bundle')
    p.add_argument('path', type=Path)

    # ID allocation creates a reservation, not a task/command/execution record. #
    p = sub.add_parser('new-id', help='Reserve a UUID4 for a NEW entity (not a task record)')
    p.add_argument('kind', choices=['execution', 'command', 'task'])
    p.add_argument('--registry-root', type=Path, required=True)
    return parser


# CLI ENTRY POINT: dispatch offline work and return explicit exit codes. #
# The generic dispatcher never sends a command to a physical robot.      #
def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == 'draft':
            from .cli_contracts.drafts import run_draft
            code, result = run_draft(args)
            print(json.dumps(result, indent=2, allow_nan=False))
            return code

        if args.command in ('examples', 'init'):
            from .cli_contracts.examples import example_catalog, example_document, copy_example
            if args.command == 'init':
                result = copy_example(args.example, args.output, expected_family=args.contract_type)
            elif args.example_command == 'list':
                result = {name: entry for name, entry in example_catalog().items()
                          if args.family is None or entry['family'] == args.family}
            elif args.example_command == 'show':
                document, meta = example_document(args.name)
                result = {'metadata': meta, 'document': document}
            else:
                result = copy_example(args.name, args.output)
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0

        if args.command == 'resolution-config':
            from .resolution.config import load_all_rules
            from .resolution.contracts import get_contract
            from .resolution.trusted_sources import TrustedSources
            binding = get_contract(args.contract_type)
            catalog = TrustedSources(document_type=args.contract_type)
            result = {'document_type': args.contract_type, 'schema_name': binding.schema_name,
                      'rule_modules': binding.rule_modules,
                      'rules': load_all_rules(args.contract_type, trusted_sources=catalog).rules,
                      'sources': dict(catalog.sources), 'defaults': dict(catalog.defaults)}
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0

        if args.command == 'validation-config':
            from .validation.domain_settings import load_domain_validation_settings
            settings = load_domain_validation_settings(args.contract_type)
            print(json.dumps({'document_type': args.contract_type, 'version': 1,
                              'required_companions': sorted(settings.required_companions)}, indent=2))
            return 0

        if args.command == 'schema':
            from .schema_registry import SchemaRegistry
            name = CONTRACT_TYPES[args.contract_type][0].schema_name
            result = SchemaRegistry().schemas[name]
            print(json.dumps(result, indent=2, allow_nan=False))
            return 0

        if args.command == 'instances':
            from .cli_contracts.schema_documents import _document
            if not args.directory.is_dir():
                raise ValueError(f'Not a directory: {args.directory}')
            validator, context, scope = CONTRACT_HANDLERS[args.contract_type].validation_context(args)
            paths = sorted(args.directory.rglob('*.json') if args.recursive
                           else args.directory.glob('*.json'))
            results = []
            for path in paths:
                try:
                    report = validator.check(_document(path), context=context)
                    results.append({'path': str(path), **report.to_dict(),
                                    'validation_scope': scope})
                except (ContractError, ValueError, OSError) as exc:
                    results.append({'path': str(path), 'valid': False, 'decision': 'REJECTED',
                                    'error': str(exc)})
            print(json.dumps({'contract_type': args.contract_type,
                              'total': len(results), 'results': results,
                              'runtime_admission': 'NOT_ASSESSED'}, indent=2, allow_nan=False))
            return 0 if all(item['valid'] for item in results) else 2

        if args.command in ('save', 'snapshot', 'snapshots', 'restore'):
            from .cli_contracts.documents import execute_document_command
            handler = CONTRACT_HANDLERS[args.contract_type]
            payload = execute_document_command(args.command, args, handler)
            print(json.dumps(payload.output, indent=2, allow_nan=False))
            return payload.exit_code

        if args.command == 'check-composite-execution':
            from .validation.composite_task_validator import CompositeExecutionValidator
            task = strict_json_loads(args.task.read_text(encoding='utf-8'))
            bindings = strict_json_loads(args.bindings.read_text(encoding='utf-8'))
            report = CompositeExecutionValidator().check(task, bindings,
                started_at=args.started_at, evaluated_at=args.evaluated_at)
            print(json.dumps({**report.to_dict(), 'runtime_admission': 'NOT_ASSESSED'}, indent=2))
            return 0 if report.decision == 'VALID' else 2

        if args.command in ('check-task', 'evaluate-task'):
            from .validation.task_contract_validator import TaskContractValidator
            from .verification.task_outcome import TaskOutcomeEvaluator
            from .cli_contracts.schema_documents import _resources

            def load_optional(path):
                return strict_json_loads(path.read_text(encoding='utf-8')) if path else None

            rules = None
            if args.rules_dir is not None:
                if not args.rules_dir.is_dir():
                    raise ValueError('Verification-rule directory unavailable')
                rules = {}
                for path in sorted(args.rules_dir.glob('*.json')):
                    rule = strict_json_loads(path.read_text(encoding='utf-8'))
                    identity = rule.get('verification_rule_id')
                    if not isinstance(identity, str) or identity in rules:
                        raise ValueError('Invalid/duplicate verification_rule_id: ' + str(identity))
                    rules[identity] = rule
            from .cli_contracts.task import load_child_tasks
            children = load_child_tasks(args.children_dir)
            policies = None
            if args.verification_policies_dir is not None:
                if not args.verification_policies_dir.is_dir():
                    raise ValueError('Verification-policy directory unavailable')
                from .validation.schema_validator import SchemaValidator
                policies = {}
                for path in sorted(args.verification_policies_dir.glob('*.json')):
                    policy = strict_json_loads(path.read_text(encoding='utf-8'))
                    report = SchemaValidator().check(policy, 'verification_policy.schema.json')
                    if not report.valid:
                        raise ValueError(f'Invalid verification policy {path}: {report}')
                    key = (policy['policy_id'], policy['policy_revision'])
                    if key in policies:
                        raise ValueError(f'Duplicate verification-policy identity {key!r}')
                    policies[key] = policy
            context = dict(profile=load_optional(args.profile),
                           capabilities=load_optional(args.capabilities),
                           zones=load_optional(args.zones),
                           resources=_resources(args.resources_dir) if args.resources_dir else None,
                           rules=rules, issue_policies=load_optional(args.issue_policies),
                           operating_context=load_optional(args.operating_context),
                           verification_policy=load_optional(args.verification_policy),
                           verification_policies=policies)
            task = strict_json_loads(args.path.read_text(encoding='utf-8'))
            if args.command == 'check-task':
                report = TaskContractValidator().check(task, children=children, **context)
                print(json.dumps({**report.to_dict(), 'runtime_admission': 'NOT_ASSESSED'}, indent=2))
                return 0 if report.decision == 'VALID' else 2
            if args.registry_root and (args.feedback or args.evidence_records):
                raise ValueError('Use either registry history or explicit event arrays')
            history = None
            if args.registry_root:
                from .storage.contract_catalog import ContractCatalog
                history = ContractCatalog(args.registry_root).execution_history(
                    task['task_id'], task['task_revision'], args.execution_id, task['robot_id'])
            feedback = (history['feedback'] if history is not None else
                        strict_json_value_loads(args.feedback.read_text(encoding='utf-8'))
                        if args.feedback else [])
            if task.get('task_type') != 'composite' and args.feedback is None and history is None:
                raise ValueError('Feedback document or --registry-root required for simple task evaluation')
            if not isinstance(feedback, list):
                raise ValueError('Feedback must be a JSON array of typed events')
            observations = (strict_json_value_loads(args.observations.read_text(encoding='utf-8'))
                            if args.observations else [])
            if not isinstance(observations, list):
                raise ValueError('Observations must be an array')
            evidence_records = (history['evidence_records'] if history is not None else
                                strict_json_value_loads(args.evidence_records.read_text(encoding='utf-8'))
                                if args.evidence_records else [])
            evidence_bindings = (strict_json_value_loads(args.evidence_bindings.read_text(encoding='utf-8'))
                                 if args.evidence_bindings else [])
            if not isinstance(evidence_records, list) or not isinstance(evidence_bindings, list):
                raise ValueError('Evidence records and bindings must be JSON arrays')
            reviews = (strict_json_value_loads(args.reviews.read_text(encoding='utf-8'))
                       if args.reviews else [])
            if not isinstance(reviews, list):
                raise ValueError('Review records must be a JSON array')
            outcome = TaskOutcomeEvaluator().evaluate(
                task, feedback, execution_id=args.execution_id, started_at=args.started_at,
                evaluated_at=args.evaluated_at, max_feedback_age_s=args.max_feedback_age,
                observations=observations, evidence_records=evidence_records,
                evidence_bindings=evidence_bindings, trusted_evidence_ids=frozenset(),
                reviews=reviews, trusted_review_ids=frozenset(),
                authorized_review_actors=frozenset(),
                children=children, execution_bindings=load_optional(args.execution_bindings),
                child_outcomes=load_optional(args.child_outcomes),
                trusted_child_execution_ids=frozenset(), **context)
            outcome['evidence_authentication'] = 'NOT_AVAILABLE_OFFLINE'
            print(json.dumps(outcome, indent=2, allow_nan=False))
            return 2  # Offline CLI cannot authenticate evidence or admit an execution. #

        if args.command == 'check-command':
            from .validation.task_command_validator import TaskCommandValidator
            command = strict_json_loads(args.path.read_text(encoding='utf-8'))
            task = strict_json_loads(args.task.read_text(encoding='utf-8'))
            known = strict_json_value_loads(args.known_commands.read_text(encoding='utf-8')) if args.known_commands else []
            if not isinstance(known, list):
                raise ValueError('Known commands must be an array')
            result = TaskCommandValidator().check(command, task, execution_id=args.execution_id,
                                                   current_state=args.current_state, now=args.now,
                                                   max_age_s=args.max_age, known_commands=known,
                                                   robot_state=strict_json_loads(args.robot_state.read_text(encoding='utf-8')) if args.robot_state else None,
                                                   max_state_age_s=args.max_state_age,
                                                   parent_task=strict_json_loads(args.parent_task.read_text(encoding='utf-8')) if args.parent_task else None,
                                                   parent_bindings=strict_json_loads(args.parent_bindings.read_text(encoding='utf-8')) if args.parent_bindings else None,
                                                   step_id=args.step_id)
            print(json.dumps(result, indent=2))
            return 0 if result['status'] in ('ELIGIBLE_FOR_EXECUTOR_REVIEW', 'ELIGIBLE_FOR_COORDINATOR_REVIEW') else 2

        if args.command == 'validate-bundle':
            from .validation.bundle import validate_bundle

            report = validate_bundle(args.path)
            print(json.dumps(report.to_dict(), indent=2, allow_nan=False))
            return 0 if report.valid else 2

        if args.command == 'assess-task':
            from .admission.task_admission import assess_task
            from .cli_contracts.schema_documents import _resources

            def load(path):
                return strict_json_loads(path.read_text(encoding='utf-8'))

            result = assess_task(load(args.path), profile=load(args.profile),
                                 capabilities=load(args.capabilities),
                                 operating_context=load(args.operating_context),
                                 semantic_zones=load(args.zones),
                                 resources=_resources(args.resources_dir),
                                 rule=load(args.rule))
            print(json.dumps({'result': result.result, 'blockers': result.blockers,
                              'candidates': result.candidates}, indent=2, allow_nan=False))
            return 2  # No offline execution approval. #

        if args.command == 'verify-phase':
            from .models.verification_rule import VerificationRule

            rule = VerificationRule.load(args.path)
            caps = strict_json_loads(args.capabilities.read_text(encoding='utf-8'))
            expected = strict_json_loads(args.expected.read_text(encoding='utf-8'))
            observations = strict_json_value_loads(args.observations.read_text(encoding='utf-8'))
            if not isinstance(observations, list):
                raise ValueError('observations must be a JSON array')
            now = datetime.fromisoformat(args.now.replace('Z', '+00:00'))
            result = rule.verify_phase(caps, phase=args.phase, task_id=args.task_id,
                                       task_revision=args.task_revision, execution_id=args.execution_id,
                                       robot_id=args.robot_id, expected=expected,
                                       observations=observations, now=now, max_age_s=args.max_age,
                                       trusted_evidence_ids=frozenset())
            print(json.dumps({'task_id': result.task_id, 'task_revision': result.task_revision,
                              'execution_id': result.execution_id, 'robot_id': result.robot_id,
                              'phase': result.phase, 'status': result.status,
                              'checks': [vars(check) for check in result.checks],
                              'evidence_authentication': 'NOT_AVAILABLE_OFFLINE',
                              'execution_verified': False}, indent=2, allow_nan=False))
            return 2  # Never report physical verification without trusted ingest. #

        if args.command == 'contract-types':
            print(json.dumps({'contract_types': sorted(CONTRACT_TYPES),
                              'robot_state': 'runtime snapshot; separate API',
                              'execution_admission': 'NOT_IMPLEMENTED'}, indent=2))
            return 0

        if args.command == 'list-registered':
            print(json.dumps(ContractCatalog(args.registry_root).list_identities(args.contract_type),
                             indent=2, allow_nan=False))
            return 0

        if args.command in ('show', 'list-revisions'):
            catalog = ContractCatalog(args.registry_root)
            if args.command == 'show':
                print(json.dumps(catalog.revision(args.contract_type, args.identity, args.revision),
                                 indent=2, allow_nan=False))
            else:
                print(json.dumps(catalog.list_revisions(args.contract_type, args.identity),
                                 indent=2, allow_nan=False))
            return 0

        # Identity reservation is independent of contract document handling. #
        if args.command == 'new-id':
            print(IdentityService(args.registry_root).allocate_new(args.kind))
            return 0

        # Delegate validation, resolution and editing to the selected family. #
        handler = CONTRACT_HANDLERS[args.contract_type]
        payload = handler.execute(args.command, args)

        # Preserve plain-string output and JSON output as distinct CLI forms. #
        if payload.output is not None:
            if isinstance(payload.output, str):
                print(payload.output)
            else:
                print(json.dumps(payload.output, indent=2, allow_nan=False))
        return payload.exit_code

    # Render expected library/input failures without a Python traceback. #
    except (ContractError, OSError, ValueError, TypeError, KeyError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
