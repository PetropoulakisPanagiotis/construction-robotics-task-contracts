"""
Static, document-scoped resolution configuration audit.

Checks referenced Draft 2020-12 schemas, field rules, validated trusted source instances, modes,
and explicitly reviewed required producer inputs. Unused permissions and possible producer-rule
overlaps are non-blocking findings; unsupported behavior remains a hard error.

No observations are synthesized.

Conditional `if/then/else` requirements are collected conservatively: each
branch needs a documented rule or producer-input review. Actual satisfiability
is still validated using representative document fixtures/tests.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from typing import Mapping

from ..types.enums import ResolutionAction, ResolutionMode
from .consistency_codes import ConsistencyCode

from ..schema_registry import SchemaRegistry
from .contracts import get_contract
from .config import load_all_rules, load_registered_policies, registered_policy_modules, validate_policy_selection
from ..errors import ConfigurationError
from .trusted_sources import TrustedSources, METHODS
from . import actions as _actions
from . import providers

@dataclass(frozen=True)
class ConsistencyIssue:
    code: str     # Issue category, e.g. RULE.PATH or SOURCE.UNKNOWN_METHOD
    path: str     # Affected field, source ID, or policy identifier
    message: str  # Explanation of the detected configuration problem

    def __post_init__(self) -> None:
        if isinstance(self.code, ConsistencyCode):
            object.__setattr__(self, 'code', self.code.value)


@dataclass
class ConsistencyReport:
    errors: list[ConsistencyIssue] = field(default_factory=list)   # Blocking configuration issues
    reviewed_inputs: list[str] = field(default_factory=list)       # Fields covered by producer review
    warnings: list[ConsistencyIssue] = field(default_factory=list) # Non-blocking configuration issues

    # Valid only when no errors exist; warnings are allowed #
    @property
    def valid(self) -> bool:
        return not self.errors

    # Record a blocking configuration error #
    def fail(self, code: str, path: str, message: str) -> None:
        self.errors.append(ConsistencyIssue(code, path, message))

    # Record a non-blocking configuration warning #
    def warn(self, code: str, path: str, message: str) -> None:
        self.warnings.append(ConsistencyIssue(code, path, message))


# Schema index has one canonical definition; do not re-export its classes.
from . import schema_index as _schema_index


# CONSISTENCY CHECKER: Are the resolution configurations compatible?         #
# Contract + schema + rules + policies + trusted sources + producer reviews. #
# Example: status_message -> registered rule/source + policy permission.     #
class ResolutionConsistencyChecker:
    def __init__(self, *, schemas: SchemaRegistry | None = None, rules=None,
                 policies=None, sources=None,
                 reviewed_inputs: Mapping[str, str] | None = None,
                 document_type: str = 'robot_state'):

        # Contract: select document family and its approved rule targets.     #
        # Example: robot_state -> schema_name + rule_modules + allowed_paths. #
        self.contract = get_contract(document_type)

        # Sources: use supplied catalog or load sources/defaults for this family. #
        self.sources = sources if sources is not None else TrustedSources(document_type=document_type)
        if self.sources.document_type != document_type:
            raise ConfigurationError('Trusted source catalog/contract mismatch')

        # Schemas: definitions used to validate paths, values and requirements. #
        self.schemas = schemas or self.sources.schemas

        # Rules: use supplied rules or load approved modules with these sources. #
        self.rules = rules if rules is not None else load_all_rules(document_type, trusted_sources=self.sources)
        if self.rules.document_type != document_type or self.rules.schema_name != self.contract.schema_name:
            raise ConfigurationError('Resolution rules document type/schema mismatch')

        # Policies: loaded definitions of allowed methods/actions per mode. #
        self.policies = policies if policies is not None else list(load_registered_policies().values())

        # Producer reviews: required field path -> documented responsibility.     #
        # Example: robot_id is supplied by the producer, not auto-generated here. #
        self.reviewed_inputs = dict(self.contract.reviewed_inputs if reviewed_inputs is None else reviewed_inputs)

    # Check configuration consistency and collect ALL detected issues.     #
    # Returns ConsistencyReport(errors, warnings, reviewed_inputs).        #
    # Does not resolve missing fields or validate live robot measurements. #
    def check(self, *, policy_selection=None) -> ConsistencyReport:
        ALLOWED_PATHS = self.contract.allowed_paths
        UNKNOWN_STATUS_PATHS = self.contract.unknown_status_paths

        report = ConsistencyReport()

        # Read field definitions from the registered document JSON Schema. #
        idx = _schema_index.SchemaPathIndex(self.schemas, self.contract.schema_name)

        # RULE TARGETS: every approved resolution field must exist in schema. #
        # Example: status_message -> idx.node("status_message") succeeds.     #
        for path in sorted(ALLOWED_PATHS):
            try:
                idx.node(path)
            except (KeyError, ValueError):
                report.fail(ConsistencyCode.RULE_ALLOWED_PATH_ABSENT.value, path,
                            'Packaged resolution rule target is absent from the contract schema')

        # Targets are derived from the reviewed packaged rules, not a second #
        # list. An authorized field without a rule no longer exists, so the  #
        # obsolete RULE.UNUSED_ALLOWED_PATH warning is unnecessary.          #

        # UNKNOWN TARGETS: authorization + field existence + enum acceptance.  #
        # Example: faults.status -> MARK_UNKNOWN only if UNKNOWN is permitted. #
        for path in sorted(UNKNOWN_STATUS_PATHS):
            if path not in ALLOWED_PATHS:
                report.fail(ConsistencyCode.RULE_UNKNOWN_STATUS_NOT_ALLOWED.value, path,
                            'UNKNOWN-status permission must also be an authorized resolution path')

            try:
                idx.node(path)
            except (KeyError, ValueError):
                report.fail(ConsistencyCode.RULE_UNKNOWN_STATUS_PATH.value, path,
                            'UNKNOWN-status permission targets a field absent from the schema')
            else:
                if ('UNKNOWN' not in idx.node(path).schema.get('enum', ())
                        or not idx.accepts(path, 'UNKNOWN')):
                    report.fail(ConsistencyCode.RULE_UNKNOWN_STATUS_SCHEMA.value, path,
                                'MARK_UNKNOWN target must have an enum supporting UNKNOWN')

        # MARK_UNKNOWN targets are likewise derived from approved YAML steps. #
        # There is no separate unused UNKNOWN permission list to audit.       #

        # POLICY OVERRIDES: validate selected field paths when provided.    #
        # Example: status_message -> ASSISTED. No matching rule -> warning. #
        if policy_selection is not None:
            if policy_selection.document_type != self.contract.document_type:
                report.fail(ConsistencyCode.POLICY_SELECTION_CONTRACT.value, 'policy_selection', 'Selected policy targets another document type')
                return report

            try:
                validate_policy_selection(policy_selection, schemas=self.schemas)
            except ConfigurationError as exc:
                report.fail(ConsistencyCode.POLICY_SELECTION_INVALID.value,'policy_selection',str(exc))

            else:
                for path in policy_selection.overrides:
                    if path not in self.rules.rules:
                        report.warnings.append(ConsistencyIssue(
                            ConsistencyCode.POLICY_SELECTION_NO_RULE.value,path,
                            'Exact-path override is valid but no resolver rule exists; it has no effect'))

        # RULE AUDIT: check target, conditions, actions and source methods.    #
        # Example: localization.pose on_present + status=LOST -> REMOVE_FIELD. #
        for name, rule in self.rules.rules.items():
            try:
                idx.node(name)
            except (KeyError, ValueError) as exc:
                report.fail(ConsistencyCode.RULE_PATH.value, name, f'Rule path absent from schema: {exc}')
                continue

            if name not in ALLOWED_PATHS:
                report.fail(ConsistencyCode.RULE_UNREGISTERED_PATH.value, name, 'Rule path is not authorized by packaged contract rule modules')

            # An optional rule may fill metadata on request, never suppress
            # resolution coverage of an actually required producer input.
            if 'optional' in rule and (rule['optional'] is not True or
                                       name in idx.required_paths()):
                report.fail(ConsistencyCode.RULE_INVALID_STEP.value, name,
                            'Only genuinely optional inputs may be marked optional')

            # A when condition must use a schema-valid field and values. #
            # Example: localization.status in [LOST, UNKNOWN].           #
            condition = rule.get('when')
            if condition:
                if not idx.condition_values_are_valid(condition.get('path', ''), condition.get('in', [])):
                    report.fail(ConsistencyCode.RULE_INVALID_CONDITION.value, name, 'Condition path/values disagree with schema')

            # when_present names another schema field whose presence is required. #
            if 'when_present' in rule:
                try:
                    idx.node(rule['when_present'])
                except (KeyError, ValueError):
                    report.fail(ConsistencyCode.RULE_INVALID_CONDITION.value, name, 'when_present path absent from schema')

            # Trigger steps: on_missing if absent; on_present if already set. #
            # Example: faults.status missing -> MARK_UNKNOWN.                 #
            for trigger in ('on_missing', 'on_present'):
                for step in rule.get(trigger, []):

                    # ACTION: validate implemented name and field-specific guards. #
                    if 'action' in step:
                        action = step['action']
                        if action not in _actions.ALLOWED_ACTIONS:
                            report.fail(ConsistencyCode.RULE_UNKNOWN_ACTION.value, name, f'Unimplemented action {action}')

                        if action == ResolutionAction.MARK_UNKNOWN.value and trigger == 'on_present':
                            report.fail(ConsistencyCode.RULE_MARK_UNKNOWN_ON_PRESENT.value, name,
                                        'MARK_UNKNOWN is only permitted under on_missing')

                        if action == ResolutionAction.MARK_UNKNOWN.value and (
                            step.get('value') != 'UNKNOWN' or
                            name not in UNKNOWN_STATUS_PATHS or
                            'UNKNOWN' not in idx.node(name).schema.get('enum', ()) or
                            not idx.accepts(name, 'UNKNOWN')
                        ):
                            report.fail(ConsistencyCode.RULE_MARK_UNKNOWN.value, name,\
                                    'MARK_UNKNOWN is not authorized by packaged rules or the field schema')

                        if action == ResolutionAction.REMOVE_FIELD.value and not idx.removable_in_condition(name, rule):
                            report.fail(ConsistencyCode.RULE_REMOVE_REQUIRED.value, name, 'Field may be required under removal condition')

                    # METHOD: check Python handler and exact source/field binding.  #
                    # Example: FILE_STATUS_MESSAGE + FILE_LOOKUP -> status_message. #
                    elif 'method' in step:
                        method, source_id = step['method'], step.get('source')
                        if method not in METHODS:
                            report.fail(ConsistencyCode.RULE_UNKNOWN_METHOD.value, name, f'Unknown method {method}')

                        if not self.sources.supports(source_id, method, name):
                            report.fail(ConsistencyCode.RULE_SOURCE.value, name, f'Unregistered or unauthorized trusted source {source_id}')
                    else:
                        report.fail(ConsistencyCode.RULE_INVALID_STEP.value, name, 'Resolution step lacks action or method')

        # REQUIRED INPUT COVERAGE: include unconditional + possible conditions.    #
        # Each path needs on_missing rule OR reviewed producer responsibility.     #
        # Example: robot_id -> producer review; missing status -> resolution rule. #
        actual_required = idx.required_paths()
        for path in sorted(actual_required):
            if path in self.rules.rules and self.rules.rules[path].get('on_missing'):
                continue

            reason = self.reviewed_inputs.get(path)
            if not isinstance(reason, str) or not reason.strip():
                report.fail(ConsistencyCode.COVERAGE_REVIEW_REQUIRED.value, path, 'Required or conditional field needs explicit producer-input review or resolution rule')
            else:
                report.reviewed_inputs.append(path)

        # STALE REVIEWS: reviewed field no longer potentially required by schema. #
        for path in sorted(set(self.reviewed_inputs) - actual_required):
            report.fail(ConsistencyCode.COVERAGE_STALE_REVIEW.value, path, 'Reviewed input is not required in current schema; review must be updated')

        # PRODUCER CONFLICT: warn if a producer-owned field can be auto-filled. #
        # REQUEST_SOURCE/REMOVE_FIELD alone do not supply a value.              #
        for path in sorted(self.reviewed_inputs.keys() & self.rules.rules.keys()):
            rule = self.rules.rules[path]
            if any('method' in step or step.get('action') == ResolutionAction.MARK_UNKNOWN.value
                   for trigger in ('on_missing', 'on_present')
                   for step in rule.get(trigger, [])):
                report.warn(ConsistencyCode.COVERAGE_PRODUCER_AUTO_RESOLUTION.value, path,
                            'Producer-reviewed field also has a \
                                    value-supplying resolution step; review source ownership')

        # SOURCE AUDIT: method implementation, target path and default values. #
        # Example: DEFAULT_STATUS_MESSAGE -> CONSTANT -> status_message.       #
        for source_id, (method, path) in self.sources.bindings.items():
            if method not in METHODS:
                report.fail(ConsistencyCode.SOURCE_UNKNOWN_METHOD.value, source_id, 'Trusted lookup has an unimplemented method')

            try:
                idx.node(path)
            except (KeyError, ValueError):
                report.fail(ConsistencyCode.SOURCE_INVALID_PATH.value, source_id, f'Trusted source targets a missing schema field: {path}')
                continue

            # Provider hooks audit method semantics; the contract owns target limits. #
            definition = self.sources.definitions[source_id]
            if method in METHODS:
                provider = providers.get_provider(method)
                if provider.audit_definition is not None:
                    for issue in provider.audit_definition(definition, idx, source_id):
                        report.fail(issue.code, issue.path, issue.message)
            for issue in self.contract.source_target_issues(source_id, definition):
                report.fail(issue.code, issue.path, issue.message)

        # POLICY AUDIT: unique registered modes and implemented permissions. #
        # STRICT cannot auto-fill, mark UNKNOWN, or remove a field.          #
        seen = set()
        for policy in self.policies:
            if policy.mode in seen:
                report.fail(ConsistencyCode.POLICY_DUPLICATE_MODE.value, policy.mode, 'Duplicate policy mode')

            seen.add(policy.mode)
            if set(policy.allowed_actions) - _actions.ALLOWED_ACTIONS or set(policy.allowed_methods) - METHODS:
                report.fail(ConsistencyCode.POLICY_UNREGISTERED.value, policy.mode, 'Policy contains unimplemented action/method')

            from .config import POLICY_PERMISSIONS
            ceilings = POLICY_PERMISSIONS.get(policy.mode)
            if ceilings is not None and (not policy.allowed_actions <= ceilings[0] or
                                         not policy.allowed_methods <= ceilings[1]):
                report.fail(ConsistencyCode.POLICY_STRICT_AUTOFILL.value, policy.mode,
                            'Resolution policy exceeds the reviewed permission ceiling')


        # Exactly one policy must exist for every registered catalog mode. #
        if seen != set(registered_policy_modules()):
            report.fail(ConsistencyCode.POLICY_MISSING_MODE.value, 'policies', 'Exactly one policy per registered catalog mode is required')

        # Report validity depends on errors, not warnings. #
        return report


# Validate the packaged resolution configuration once per document type.   #
# Example: robot_state -> schemas + rules + sources + policies + coverage. #
# Called on first use; successful checks are cached for later calls.       #
@lru_cache(maxsize=None)
def assert_default_resolution_consistency(document_type: str = 'robot_state') -> None:
    """
    Audit packaged configuration; custom configurations are checked separately.
    """

    # Create checker and audit all registered configuration components. #
    report = ResolutionConsistencyChecker(document_type=document_type).check()

    # Reject configuration if any blocking consistency errors exist. #
    if report.errors:
        raise ConfigurationError(
            'Resolution consistency failure: ' +
            '; '.join(f'{e.code} {e.path}: {e.message}' for e in report.errors)
        )
