"""
Shared, fail-closed field-resolution engine; no persistence or robot commands.
"""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any, Mapping

from ..constants import DEFAULT_RESOLUTION_MODE
from ..types.enums import ResolutionActionOutcome, Severity

from ..base import get_path, set_path
from ..errors import ConfigurationError
from ..base import ContractValidator
from ..schema_registry import SchemaRegistry
from .contracts import get_contract
from .config import (ResolutionPolicy, ResolutionRules, PolicySelection,
                     load_registered_policies, load_all_rules, validate_policy_selection)
from .trusted_sources import TrustedSources
from .source_types import SourceUnavailable
from .result import ResolutionActionRecord, PolicyDecision, ResolutionResult
from . import actions as _actions


_MISSING = object()


# RESOLUTION ENGINE: shared field completion without robot commands or I/O. #
# Candidate -> conditions -> field policy -> provider/action -> validation. #
# Example: missing status_message -> FILE_LOOKUP -> TEMPLATE -> CONSTANT.   #
# Resolved candidate data is not verified physical robot evidence.          #
class ResolutionEngine:
    def __init__(self, mode: str | None = None, *,
                 policy: ResolutionPolicy | None = None,
                 policy_selection: PolicySelection | None = None,
                 rules: ResolutionRules | None = None,
                 validator: ContractValidator | None = None,
                 schemas: SchemaRegistry | None = None,
                 trusted_sources: TrustedSources | None = None,
                 document_type: str):

        # Contract: bind the resolver to an implemented document family.  #
        # Example: robot_state -> registered schema and validation hooks. #
        self.contract = get_contract(document_type)

        # Selection: global default and optional exact-property overrides. #
        # An explicit mode must agree with the selected document default.  #
        # No selection -> ASSISTED by default; do not auto-load YAML here. #
        if policy_selection is None:
            chosen = (mode or DEFAULT_RESOLUTION_MODE).upper()
            policy_selection = PolicySelection(default_mode=chosen, document_type=document_type)
        elif mode is not None and mode.upper() != policy_selection.default_mode:
            raise ConfigurationError('mode conflicts with policy selection default')

        if policy_selection.document_type != document_type:
            raise ConfigurationError('Policy selection document type does not match resolver')
            
        self.policy_selection = policy_selection

        # Sources: approved source/default IDs -> (method, target field). #
        self.schemas = schemas if schemas is not None else (
            trusted_sources.schemas if trusted_sources is not None else SchemaRegistry())
        self.trusted_sources = trusted_sources or TrustedSources(
            document_type=document_type, schemas=self.schemas)
        if self.trusted_sources.document_type != document_type:
            raise ConfigurationError('Trusted sources document type does not match resolver')

        # Rules: WHAT to attempt; approved sources specify WHERE data comes from. #
        self.rules = rules if rules is not None else load_all_rules(
            document_type, trusted_sources=self.trusted_sources
        )
        if self.rules.document_type != document_type or self.rules.schema_name != self.contract.schema_name:
            raise ConfigurationError('Resolution rules document type/schema mismatch')

        # Validator: check policy override paths against the document schema. #
        self.validator = validator if validator is not None else self.contract.validator_factory(schemas=self.schemas)
        validate_policy_selection(self.policy_selection,
                                  schemas=self.schemas)

        # Policies: resolve mode -> registered permitted methods/actions.       #
        # Example: ASSISTED permits FILE_LOOKUP; STRICT permits no providers.  #
        self.policies = dict(load_registered_policies())
        if policy is not None:
            if policy.mode != self.policy_selection.default_mode:
                raise ConfigurationError('Policy/mode mismatch')
            self.policies[policy.mode] = policy
            
        self.policy = self.policies[self.policy_selection.default_mode]

        from .consistency import ResolutionConsistencyChecker, assert_default_resolution_consistency

        # Configuration audit: packaged settings use a cached consistency check. #
        # Injected policy/rules/validator/sources must be checked separately.    #
        if all(x is None for x in (policy, rules, validator, trusted_sources, schemas)):
            assert_default_resolution_consistency(document_type)
        else:
            # Custom configurations cannot rely on the packaged audit cache. #
            report = ResolutionConsistencyChecker(
                schemas=self.schemas,
                rules=self.rules,
                policies=list(self.policies.values()),
                sources=self.trusted_sources,
                document_type=document_type,
            ).check()
            if report.errors:
                raise ConfigurationError(
                    'Resolution configuration inconsistent: ' +
                    '; '.join(f'{e.code} {e.path}: {e.message}' for e in report.errors)
                )

    # Resolve a candidate using selected policies, rules and trusted sources.    #
    # original: input contract dict; context: contract-specific validation data. #
    # registry_root: trusted file/profile lookup root (not an output path).      #
    # Returns ResolutionResult(candidate, actions, report, policy decisions).    #
    def resolve(self, original: Mapping[str, Any], *, context: Any = None,
                registry_root: Path | str | None = None,
                include_optional: bool = False) -> ResolutionResult:
        if not isinstance(original, dict):
            raise TypeError('Expected object')
        if not isinstance(include_optional, bool):
            raise TypeError('include_optional must be boolean')

        # Candidate: work on a copy; never modify the caller's input. #
        candidate = deepcopy(original)
        audit = []

        # Context: bind/reuse contract-specific validation references. #
        # Example: registered robot profile for robot_state.           #
        effective_context = self.contract.prepare_context(context, self.validator)
        session = self.contract.context_session(effective_context, registry_root)

        # POLICY OVERRIDES: report selections without matching field rules. #
        # These overrides are audit-only and cannot invent new behavior.    #
        decisions = []
        for override_path in self.policy_selection.overrides:
            if override_path not in self.rules.rules:
                decisions.append(PolicyDecision(
                    override_path,
                    self.policy_selection.effective_mode(override_path),
                    'PROPERTY_OVERRIDE_UNUSED_NO_RULE', False
                ))

        # FIELD RULES: evaluate in registered order on the current candidate.  #
        # Earlier updates may affect the conditions of subsequent field rules. #
        for path, rule in self.rules.rules.items():
            session.ensure(candidate)

            # when_present: require another field to exist before applying rule. #
            parent = rule.get('when_present')
            if parent and get_path(candidate, parent, _MISSING) is _MISSING:
                continue

            # when: require a field to have one of the configured values. #
            # Example: localization.status in [LOST, UNKNOWN].          #
            cond = rule.get('when')
            if cond and get_path(candidate, cond['path'], _MISSING) not in cond['in']:
                continue

            # Optional container handling belongs to the contract binding. #
            if self.contract.skip_rule(path, candidate, session.context):
                continue

            # Trigger: choose on_present or on_missing for the target field.   #
            # Example: localization.pose + LOST -> on_present REMOVE_FIELD.    #
            present = get_path(candidate, path, _MISSING) is not _MISSING
            # Optional descriptive metadata is not auto-created by default.
            if not present and rule.get('optional') and not include_optional:
                continue
            steps = rule.get('on_present' if present else 'on_missing', [])
            if not steps:
                continue

            # Effective policy: use an exact-property override or global default. #
            mode = self.policy_selection.effective_mode(path)
            origin = self.policy_selection.policy_origin(path)
            effective_policy = self.policies[mode]
            decisions.append(PolicyDecision(path, mode, origin, True))

            # STEPS: attempt permitted operations in order; stop at first handled. #
            # Denied or unavailable methods can fall through to later steps.       #
            for act in steps:
                # METHOD: authorize provider lookup before retrieving source value. #
                # Example: FILE_STATUS_MESSAGE -> FILE_LOOKUP -> status_message.    #
                if 'method' in act:
                    method = act['method']
                    if method not in effective_policy.allowed_methods:
                        audit.append(ResolutionActionRecord(
                            path, method, ResolutionActionOutcome.NOT_PERMITTED.value, 'POLICY',
                            'Mode does not permit source method', mode, origin
                        ))
                        continue

                    try:
                        found = self.trusted_sources.resolve(
                            source_id=act['source'], method=method,
                            target_path=path, doc=candidate,
                            registry_root=registry_root
                        )
                    except SourceUnavailable as exc:
                        audit.append(ResolutionActionRecord(
                            path, method, ResolutionActionOutcome.SOURCE_UNAVAILABLE.value, act['source'],
                            str(exc), mode, origin
                        ))
                        continue

                    # Apply candidate source data; final validation comes later. #
                    set_path(candidate, path, found.value, create=True)
                    audit.append(ResolutionActionRecord(
                        path, method, ResolutionActionOutcome.APPLIED.value, found.provenance,
                        'Value supplied as candidate; must pass final validation',
                        mode, origin
                    ))
                    
                    break

                # ACTION: authorize and dispatch a fixed Python handler. #
                name = act['action']
                if name not in effective_policy.allowed_actions:
                    audit.append(ResolutionActionRecord(
                        path, name, ResolutionActionOutcome.NOT_PERMITTED.value, 'POLICY',
                        'Mode does not allow action', mode, origin
                    ))
                    
                    continue

                # Fixed handlers: MARK_UNKNOWN, REMOVE_FIELD, REQUEST_SOURCE. #
                # The engine still owns permission checks and audit records.  #
                handler = _actions.ACTION_HANDLERS.get(name)
                if handler is None:
                    raise ConfigurationError(f'No action handler: {name}')
                
                effect = handler(candidate, path)
                audit.append(ResolutionActionRecord(
                    path, name, effect.outcome, effect.source,
                    effect.note, mode, origin
                ))
                
                break

        # FINAL VALIDATION: validate the complete candidate, not individual edits. #
        # APPLIED does not mean accepted or verified. An unresolved request is an  #
        # UNKNOWN blocking finding, not a robot command or emergency-stop action.  #
        session.ensure(candidate)
        report = self.validator.check(candidate, context=session.context)

        # The contract session owns reference failures and their diagnostic paths. #
        report.extend(session.report)

        # Unfulfilled REQUEST_SOURCE operations block snapshot completeness. #
        for item in audit:
            if item.outcome == ResolutionActionOutcome.REQUIRED_SOURCE.value:
                report.add('resolution', Severity.UNKNOWN.value, 'RESOLUTION.SOURCE_REQUIRED',
                           f'Authoritative source required for {item.path}',
                           item.path, blocking=True)

        return ResolutionResult(candidate, audit, report, decisions,
                                self.policy_selection.default_mode)
