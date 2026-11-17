"""
Strict declarative YAML loader; action set is deliberately fixed in Python.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from types import MappingProxyType
from collections.abc import Mapping
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Any
import yaml
import re

from ..types.enums import PolicyOrigin, ResolutionAction, ResolutionMode, SourceMethod

from ..errors import ConfigurationError
from ..schema_registry import SchemaRegistry
from ..yaml_loader import NoDuplicateSafeLoader
from .contracts import get_contract
from .schema_index import SchemaPathIndex
from .trusted_sources import TrustedSources, METHODS
from . import actions as _actions


def _load(source: str | Path, package: str) -> dict[str, Any]:
    """
    Load an explicit YAML path or a packaged relative module name.

    Packaged relative paths are resolved under the ``resolution`` package.
    Rule module IDs are mapped to each contract's ``rules/`` folder.
    No path traversal or
    fallback to an obsolete flat module name is allowed.
    """
    path = Path(source)
    if path.is_file():
        text = path.read_text(encoding='utf-8')
    else:
        if (path.is_absolute() or not path.parts or
                any(part in ('.', '..') for part in path.parts) or
                path.suffix not in ('', '.yaml')):
            raise FileNotFoundError(path)

        resource_path = path if path.suffix == '.yaml' else Path(str(path) + '.yaml')
        text = resources.files(package).joinpath(*resource_path.parts).read_text(encoding='utf-8')

    try:
        data = yaml.load(text, Loader=NoDuplicateSafeLoader)
    except yaml.YAMLError as exc:
        raise ConfigurationError(str(exc)) from exc

    if not isinstance(data, dict):
        raise ConfigurationError('YAML root must be a mapping')

    return data

##################
# Policy-related #
##################

@dataclass(frozen=True)
class ResolutionPolicy:
    mode: str      # ASSISTED
    policy_id: str # v1 etc
    allowed_actions: frozenset[str]
    allowed_methods: frozenset[str]

    def __post_init__(self) -> None:
        # Built-in enums are accepted at Python boundaries; catalogs keep string IDs. #
        mode = self.mode.value if isinstance(self.mode, ResolutionMode) else self.mode
        object.__setattr__(self, 'mode', mode)
        object.__setattr__(self, 'allowed_actions', frozenset(
            action.value if isinstance(action, ResolutionAction) else action for action in self.allowed_actions))
        object.__setattr__(self, 'allowed_methods', frozenset(
            method.value if isinstance(method, SourceMethod) else method for method in self.allowed_methods))


@dataclass(frozen=True)
class PolicySelection:
    """
    Global default + optional exact-path policy selections (never a permission ceiling).

    This is only a selection of existing policies, not a way to introduce
    resolution methods, executable providers, or changes to the state schema.
    """
    default_mode: str # Global
    overrides: Mapping[str, str] = field(default_factory=dict) # Per field, for all fields
    document_type: str = field(kw_only=True)

    def __post_init__(self):
        get_contract(self.document_type)  # Reject unimplemented families
        if isinstance(self.default_mode, ResolutionMode):
            object.__setattr__(self, 'default_mode', self.default_mode.value)

        if not isinstance(self.default_mode, str) or self.default_mode not in registered_policy_modules():
            raise ConfigurationError(f'Unknown default resolution mode: {self.default_mode}')

        if not isinstance(self.overrides, Mapping):
            raise ConfigurationError('Policy overrides must be a mapping')

        entries = {path: mode.value if isinstance(mode, ResolutionMode) else mode
                   for path, mode in self.overrides.items()}
        for path, mode in entries.items():
            if not isinstance(path, str) or not path or not isinstance(mode, str) or mode not in registered_policy_modules():
                raise ConfigurationError(f'Invalid field policy selection: {path!r} -> {mode!r}')

        # Read only #
        object.__setattr__(self, 'overrides', MappingProxyType(entries))

    # If not exist -> default #
    def effective_mode(self, path: str) -> str:
        return self.overrides.get(path, self.default_mode)

    def policy_origin(self, path: str) -> str:
        return PolicyOrigin.PROPERTY_OVERRIDE.value if path in self.overrides else PolicyOrigin.GLOBAL_DEFAULT.value


def validate_policy_selection(selection: PolicySelection, *, schemas: SchemaRegistry | None = None) -> None:
    """
    Validate policy override paths against the document JSON Schema.
    """

    # e.g robot_state #
    contract = get_contract(selection.document_type)

    # Use the provided schema registry, or the cached packaged schema index #
    if schemas is not None:
        index = SchemaPathIndex(schemas, contract.schema_name)
    else:
        index = _packaged_schema_index(selection.document_type)

    # Path -> field. #
    for path in selection.overrides:
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*', path):
            raise ConfigurationError(f'Unsupported property selector: {path}')

        # Prevent selecting inside arrays, since the current resolver operates #
        # on whole JSON object paths, not indexed or wildcard array elements.  #
        tokens=path.split('.')
        for i in range(1, len(tokens)):
            prefix='.'.join(tokens[:i])

            # Each parent #
            try:
                parent = index.node(prefix)
            except (KeyError, ValueError) as exc:
                raise ConfigurationError(f'Policy override path absent from schema: {path}') from exc

            # Not applied in arrays:                                                                      #
            # attachments is allowed; attachments.status is not supported by the current policy selector. #
            if parent.schema.get('type') == 'array':
                raise ConfigurationError(f'Per-array-item overrides are not implemented: {path}')

        # Complete field #
        try:
            index.node(path) # node = index.node("subsystems.mobile_base.localization.status")
        except (KeyError, ValueError) as exc:
            raise ConfigurationError(f'Policy override path absent from schema: {path}') from exc

# "which policy is applied per field #
def load_policy_selection(name_or_path: str | Path = 'robot_state') -> PolicySelection:
    """
    Load a validated explicit selection (or packaged sample by name).
    """
    obj = _load(Path(name_or_path) if Path(name_or_path).is_file() else Path('policies/selections') / name_or_path, 'resolution')

    _validate_config_schema(obj, 'resolution_policy_selection.schema.json', 'policy selection')

    if obj['version'] != 1:
        raise ConfigurationError('Unsupported policy selection version')

    get_contract(obj['document_type'])
    choices = obj['resolution_policy'] # dict

    selection = PolicySelection(choices['default'], choices.get('overrides', {}), document_type=obj['document_type'])

    validate_policy_selection(selection)

    return selection

#################
# Rules-related #
#################
@dataclass(frozen=True)
class ResolutionRules:
    rules: dict[str, dict[str, Any]] # status_message -> {on_missing, ...}
    document_type: str = 'robot_state'
    schema_name: str = 'robot_state.schema.json'

@lru_cache(maxsize=1)
def _configuration_schemas() -> SchemaRegistry:
    """
    Return a cached registry of packaged JSON Schemas.
    """
    return SchemaRegistry()


def _validate_config_schema(obj: dict[str, Any], name: str, label: str) -> None:
    """
    Validate the common YAML grammar before semantic/field-specific checks.

    These schemas do not make a new field, provider, or document family
    executable. All existing Python checks below remain authoritative.
    """
    errors = _configuration_schemas().validate_errors(obj, name)
    if errors:
        error = errors[0] # First error
        location = '.'.join(str(part) for part in error.absolute_path) or '<root>'
        raise ConfigurationError(f'{label} JSON Schema violation at {location}: {error.message}')

# Packaged allowlist: a new policy YAML alone cannot register another mode.
@lru_cache(maxsize=1)
def registered_policy_modules() -> Mapping[str, str]:
    """Return approved policy mode -> packaged module names from the catalog."""
    try:
        raw = resources.files('resolution').joinpath('policies', 'catalog.yaml').read_text(encoding='utf-8')
        obj = yaml.load(raw, Loader=NoDuplicateSafeLoader)
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise ConfigurationError(f'Invalid packaged policy catalog: {exc}') from exc
    if not isinstance(obj, dict):
        raise ConfigurationError('Policy catalog must be a YAML mapping')
    _validate_config_schema(obj, 'resolution_policy_catalog.schema.json', 'policy catalog')
    # ASSISTED is the documented default; STRICT has a fixed safety restriction.
    modes = dict(obj['modes'])
    if ResolutionMode.ASSISTED.value not in modes or ResolutionMode.STRICT.value not in modes:
        raise ConfigurationError('Policy catalog must register ASSISTED and STRICT')
    if len(set(modes.values())) != len(modes):
        raise ConfigurationError('Each registered policy mode needs its own YAML module')
    return MappingProxyType(modes)


def load_registered_policies() -> Mapping[str, ResolutionPolicy]:
    """Load every explicitly registered policy, verifying mode/module identity."""
    policies = {}
    for mode, module in registered_policy_modules().items():
        policy = load_policy(module)
        if policy.mode != mode:
            raise ConfigurationError(f'Policy module {module} declares {policy.mode}, expected {mode}')
        policies[mode] = policy
    return MappingProxyType(policies)


# What a policy allows (operation) #
# Maximum permissions for each reviewed mode. Custom policy files may only
# remove operations, not re-enable unsafe operations under a stricter mode.
POLICY_PERMISSIONS = MappingProxyType({
    ResolutionMode.STRICT.value: (
        frozenset({ResolutionAction.REQUEST_SOURCE.value}), frozenset()),
    ResolutionMode.ASSISTED.value: (
        frozenset({ResolutionAction.REQUEST_SOURCE.value}),
        frozenset({SourceMethod.REGISTRY_LOOKUP.value, SourceMethod.FILE_LOOKUP.value})),
    ResolutionMode.FLEXIBLE.value: (
        frozenset({ResolutionAction.REQUEST_SOURCE.value, ResolutionAction.MARK_UNKNOWN.value}),
        frozenset({SourceMethod.REGISTRY_LOOKUP.value, SourceMethod.FILE_LOOKUP.value,
                   SourceMethod.TEMPLATE.value, SourceMethod.CONSTANT.value,
                   SourceMethod.ENUM_DEFAULT.value})),
})


def validate_policy_permissions(policy: ResolutionPolicy) -> None:
    """Reject permission escalation, including injected Python policies."""
    ceilings = POLICY_PERMISSIONS.get(policy.mode)
    if ceilings is None:
        raise ConfigurationError(f'Unregistered resolution mode: {policy.mode}')
    allowed_actions, allowed_methods = ceilings
    if not policy.allowed_actions <= allowed_actions or not policy.allowed_methods <= allowed_methods:
        raise ConfigurationError(f'{policy.mode} policy exceeds reviewed resolution permissions')


def load_policy(name_or_path:str|Path) -> ResolutionPolicy:

    # Explicit custom paths are permitted; packaged modules must be registered.
    if not Path(name_or_path).is_file():
        module = str(name_or_path).removesuffix('.yaml')
        if module not in registered_policy_modules().values():
            raise ConfigurationError(f'Unregistered packaged policy module: {name_or_path}')

    # Load and validate #
    obj = _load(Path(name_or_path) if Path(name_or_path).is_file() else Path('policies') / name_or_path, 'resolution')
    _validate_config_schema(obj, 'resolution_policy.schema.json', 'policy')

    if type(obj['version']) is not int or obj['version']!=1:
        raise ConfigurationError('Policy version must be 1')

    if obj['mode'] not in registered_policy_modules():
        raise ConfigurationError('Invalid mode')

    if not isinstance(obj['policy_id'],str) or not obj['policy_id']:
        raise ConfigurationError('Invalid policy ID')

    actions = obj['allowed_actions']
    if not isinstance(actions,list) or any(a not in _actions.ALLOWED_ACTIONS for a in actions) or len(set(actions))!=len(actions):
        raise ConfigurationError('Policy has duplicate/unregistered actions')

    methods = obj['allowed_methods']
    if not isinstance(methods,list) or any(not isinstance(m,str) or m not in METHODS for m in methods) or len(set(methods))!=len(methods):
        raise ConfigurationError('Policy has duplicate/unregistered methods')

    policy = ResolutionPolicy(obj['mode'], obj['policy_id'], frozenset(actions), frozenset(methods))
    validate_policy_permissions(policy)
    return policy

@lru_cache(maxsize=None)
def _packaged_schema_index(document_type: str = 'robot_state') -> SchemaPathIndex:
    """
    Return a cached field-path index for the registered document schema.
    """

    return SchemaPathIndex(SchemaRegistry(), get_contract(document_type).schema_name)

def load_rules(path: str|Path = 'robot_state/common', *, trusted_sources: TrustedSources | None = None, document_type: str = 'robot_state') -> ResolutionRules:

    # Load one rule module and validate #
    # Logical module IDs stay contract-qualified; no old resource tree is read. #
    module = Path(path)
    if module.is_file():
        obj = _load(module, 'resolution')
    elif len(module.parts) == 2:
        family, name = module.parts
        name = name.removesuffix('.yaml')
        if not all(re.fullmatch(r'[a-z][a-z0-9_]*', part) for part in (family, name)):
            raise FileNotFoundError(path)
        obj = _load(Path('contracts') / family / 'rules' / name, 'resolution')
    else:
        raise FileNotFoundError(path)
    declared_type = obj.get('document_type')
    if declared_type != document_type:
        raise ConfigurationError(f'Rules must target {document_type} v2')

    contract = get_contract(document_type)
    _validate_config_schema(obj, 'resolution_rules.schema.json', 'rules')

    if type(obj['version']) is not int or obj['version'] != 2 or \
            obj['document_type']!=contract.document_type or obj['schema_name']!=contract.schema_name:
        raise ConfigurationError(f'Rules must target {contract.document_type} v2')

    # All rules of this module #
    entries = obj['rules']
    if not isinstance(entries,dict):
        raise ConfigurationError('rules must be mapping')

    # Valid rules #
    if set(entries) - contract.allowed_paths:
        raise ConfigurationError(f'Unregistered rule fields: {sorted(set(entries)-contract.allowed_paths)}')

    configured_sources = trusted_sources if trusted_sources is not None else TrustedSources(document_type=document_type)
    index = SchemaPathIndex(configured_sources.schemas, contract.schema_name)

    # Iterate rules #
    for field,rule in entries.items():
        # Missing field #
        try:
            index.node(field)
        except (KeyError, ValueError) as exc:
            raise ConfigurationError(f'Rule path missing from actual schema: {field}') from exc

        if not isinstance(rule, dict):
            raise ConfigurationError('Each rule must be a mapping')

        # Optional completion must be explicitly requested and cannot hide
        # an always-required or conditionally required producer input.
        if rule.get('optional') and field in index.required_paths():
            raise ConfigurationError(f'Required field cannot be marked optional: {field}')

        # Presence condition #
        if 'when_present' in rule:
            if rule['when_present'] == field:
                raise ConfigurationError(f'Field cannot depend on its own presence: {field}')

            # Parent should exist #
            try:
                index.node(rule['when_present'])
            except (KeyError, ValueError) as exc:
                raise ConfigurationError(f'when_present missing from schema for {field}') from exc

        # Example: Resolve status_message only when the robot is STOPPED.
        #
        # rules:
        #   status_message:                                # Target field
        #     when:
        #       path: subsystems.mobile_base.motion_state  # Condition field
        #       in: [STOPPED]                              # Accepted condition values
        #     on_missing:                                  # If status_message is missing
        #       - action: REQUEST_SOURCE
        #
        # Validate the optional 'when' condition:
        # - 'when' must be a dictionary with 'path' and 'in'.
        # - 'in' must be a nonempty list of strings.
        # - The condition path and values must be compatible with the JSON Schema.
        # - Actual condition matching happens later in ResolutionEngine.

        if 'when' in rule:
            when = rule['when']

            if not isinstance(when, dict):
                raise ConfigurationError('when must be mapping')

            if (
                not isinstance(when['in'], list)
                or not when['in']
                or any(not isinstance(v, str) for v in when['in'])
                or not index.condition_values_are_valid(when['path'], when['in'])
            ):
                raise ConfigurationError('Invalid or schema-incompatible conditional check')

        # Example 1: Resolve a missing status_message using ordered providers.
        #
        # rules:
        #   status_message:
        #     on_missing:
        #       - {method: FILE_LOOKUP, source: FILE_STATUS_MESSAGE}
        #       - {method: TEMPLATE, source: ROBOT_STATUS_NOTE}
        #       - {method: CONSTANT, source: DEFAULT_STATUS_MESSAGE}
        #
        # Example 2: Mark a missing fault status as UNKNOWN.
        #
        # rules:
        #   faults.status:
        #     on_missing:
        #       - {action: MARK_UNKNOWN, value: UNKNOWN}
        #
        # Example 3: Handle an already-present field (illustrative).
        #
        # rules:
        #   status_message:
        #     on_present:
        #       - {action: REQUEST_SOURCE}
        #
        # on_missing -> Target field is absent.
        # on_present -> Target field already exists. 
        #   Example: localization.status is LOST/UNKNOWN and pose exists              
        #              -> REMOVE_FIELD to avoid retaining an invalid pose. 
        # Each branch contains ordered resolution steps (methods or actions).
        # Validate their definitions here; the engine evaluates them later.

        for trigger in ('on_missing', 'on_present'):
            if trigger not in rule:
                continue

            # Steps must be a nonempty list #
            actions = rule[trigger]
            if not isinstance(actions, list) or not actions:
                raise ConfigurationError('Actions must be nonempty list')

            for a in actions:

                # Each step must be a dictionary #
                if not isinstance(a, dict):
                    raise ConfigurationError('Action must be mapping')

                # Exactly one: provider method OR built-in action #
                if ('action' in a) == ('method' in a):
                    raise ConfigurationError(
                        'Each resolution step must use exactly one action or method'
                    )

                # METHOD: Check implementation and authorized source binding #
                if 'method' in a:

                    if a['method'] not in METHODS or not isinstance(a['source'], str):
                        raise ConfigurationError('Unregistered resolution method/source')

                    # Source ID -> registered method + target field #
                    if not configured_sources.supports(a['source'], a['method'], field):
                        raise ConfigurationError(f'Source is not registered for field: {field}')

                    continue  # Method validated; skip built-in action checks.

                # ACTION: Must be a recognized built-in operation #
                if a['action'] not in _actions.ALLOWED_ACTIONS:
                    raise ConfigurationError('Unknown action')

                # MARK_UNKNOWN: Only approved status fields accepting UNKNOWN #
                if a['action'] == ResolutionAction.MARK_UNKNOWN.value:
                    if (
                        field not in contract.unknown_status_paths
                        or a.get('value') != 'UNKNOWN'
                        or 'UNKNOWN' not in index.node(field).schema.get('enum', ())
                        or not index.accepts(field, 'UNKNOWN')
                    ):
                        raise ConfigurationError(
                            'Only explicit schema-supported status fields may be marked UNKNOWN'
                        )

                # Only MARK_UNKNOWN can specify a value #
                elif 'value' in a:
                    raise ConfigurationError('Only MARK_UNKNOWN may have value')

                # REMOVE_FIELD: Removal must be compatible with schema conditions #
                if (
                    a['action'] == ResolutionAction.REMOVE_FIELD.value
                    and not index.removable_in_condition(field, rule)
                ):
                    raise ConfigurationError(
                        f'Cannot establish conditional removal safety for {field}'
                    )

    return ResolutionRules(entries, contract.document_type, contract.schema_name)

def load_all_rules(
    document_type: str = 'robot_state',
    *,
    trusted_sources: TrustedSources | None = None
) -> ResolutionRules:
    """
    Load, validate, and combine all registered rule modules for a document.
    """

    # Check the implemented contract before loading its source catalog.
    try:
        contract = get_contract(document_type)
    except ConfigurationError as exc:
        raise ConfigurationError(f'Unsupported rules document type: {document_type}') from exc

    # Use provided sources or load the registered source/default catalogs.
    configured_sources = (
        trusted_sources
        if trusted_sources is not None
        else TrustedSources(document_type=document_type)
    )

    # Load only rule modules approved by the contract manifest #
    modules = contract.rule_modules
    combined = {}

    for name in modules:
        # Validate each module and collect its field-specific rules #
        for field, rule in load_rules(name, trusted_sources=configured_sources, document_type=document_type).rules.items():

            # A field must not have rules in multiple modules # 
            if field in combined:
                raise ConfigurationError(f'Duplicate rule field across modules: {field}')

            combined[field] = rule

    # Return all validated rules with their document/schema identity #
    return ResolutionRules(combined, document_type, contract.schema_name)

# 1. RULE: What should I try for a particular field?
#    File: resolution/contracts/robot_state/rules/common.yaml
#    Example: status_message.on_missing
#      -> FILE_LOOKUP using FILE_STATUS_MESSAGE
#      -> TEMPLATE using ROBOT_STATUS_NOTE
#      -> CONSTANT using DEFAULT_STATUS_MESSAGE
#    The rule defines the ordered resolution attempts.

# 2. POLICY: Which actions/methods am I allowed to use?
#    File: resolution/policies/assisted.yaml
#    Example:
#      mode: ASSISTED
#      allowed_methods: [CONSTANT, TEMPLATE, FILE_LOOKUP,
#                        REGISTRY_LOOKUP, ENUM_DEFAULT]
#      allowed_actions: [MARK_UNKNOWN, REMOVE_FIELD, REQUEST_SOURCE]
#    The policy defines permissions, not which field to resolve.

# 3. SELECTION: Which policy applies to a particular field?
#    File: resolution/policies/selections/robot_state.yaml
#    Example:
#      default: STRICT
#      overrides:
#        status_message: ASSISTED
#    So status_message uses ASSISTED; other fields use STRICT
#    unless explicitly overridden.

# 4. SOURCE: Where do I retrieve the requested value?
#    File: resolution/sources/robot_state.yaml
#    Example:
#      FILE_STATUS_MESSAGE:
#        method: FILE_LOOKUP
#        target_path: status_message
#        provider: JSON_FIELD
#        path: resolution_notes/status_message.json
#        field: status_message
#    The registered provider reads the specified field from an
#    approved file under the configured registry root.

# 5. DEFAULT: What predefined value may I supply?
#    File: resolution/contracts/robot_state/defaults.yaml
#    Example:
#      DEFAULT_STATUS_MESSAGE:
#        method: CONSTANT
#        target_path: status_message
#        value: "No additional status information supplied (generated note)"
#    This is a predefined descriptive fallback, not a robot observation.

# YAML LOADING:
# config.py:
#   load_policy()           -> _load()
#   load_policy_selection() -> _load()
#   load_rules()            -> _load()
#
# trusted_sources.py:
#   TrustedSources()            -> _read_configuration() for sources
#   load_defaults_for_contract()-> _read_configuration() for defaults
#
# Both generic readers parse YAML. The specialized loaders validate
# configuration structure, bindings, permissions, and schema paths.
# ResolutionEngine evaluates the rules against a candidate document.

# CURRENT ROBOT_STATE RESOLUTION BINDINGS
# ---------------------------------------
# Field             Method           Catalog    Source ID
# -------------------------------------------------------------------
# profile_revision  REGISTRY_LOOKUP  sources    ACTIVE_PROFILE_REVISION
# status_message    FILE_LOOKUP      sources    FILE_STATUS_MESSAGE
# status_message    TEMPLATE         defaults   ROBOT_STATUS_NOTE
# status_message    CONSTANT         defaults   DEFAULT_STATUS_MESSAGE
# faults.status     ENUM_DEFAULT     defaults   UNKNOWN_FAULT_STATUS
#
# EXPLANATION:
# 1. profile_revision:
#    -> REGISTRY_LOOKUP retrieves the active registered robot profile revision.
#
# 2. status_message:
#    -> FILE_LOOKUP tries to read an approved status message from a JSON file.
#    -> TEMPLATE can generate a predefined message using the robot_id.
#    -> CONSTANT can supply a fixed descriptive fallback message.
#    -> These attempts are ordered by the corresponding resolution rule.
#
# 3. faults.status:
#    -> ENUM_DEFAULT can supply the schema-supported UNKNOWN status.
#    -> UNKNOWN does not mean the robot has been verified fault-free.
#
# HOW RESOLUTION WORKS:
# - A rule identifies the field and ordered resolution steps.
# - Policy selection determines the effective policy for that field.
# - The policy determines which actions and methods are permitted.
# - TrustedSources checks the source ID, method, and target-field binding.
# - The corresponding Python provider returns a SourceValue(value, provenance).
# - ResolutionEngine handles the candidate update, audit, and validation.
#
# IMPORTANT:
# - Sources and defaults are both registered in TrustedSources.definitions.
# - A registered source/default is not automatically executed.
# - A rule must reference it, and the selected policy must permit its method.
# - A successful lookup or fallback does not guarantee valid robot state.
# - Final schema and semantic validation are still required.
# - Generated defaults must never be treated as physical sensor evidence.
