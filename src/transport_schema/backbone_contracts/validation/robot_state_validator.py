"""
Offline robot-state checks: structure, context, consistency and timestamps.

Passing schema validation does NOT establish freshness, hardware availability,
safety, or eligibility to execute a task. Profile context is an explicitly loaded
projection of a registry record, never inferred from the snapshot itself.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timedelta, timezone
from math import isfinite
from copy import deepcopy
from pathlib import Path
from typing import Any, Mapping

from ..timestamps import parse_timestamp
from ..types.identifiers import RobotId
from ..types.robot_state import (MotionState, LocalizationStatus, ObservationStatus,
                                 OperationalState, AttachmentStatus, PowerStatus,
                                 FaultSeverity, JointVelocityUnit)
from ..types.enums import Severity
from ..constants import PROFILE_REVISION_FIELD, ROBOT_ID_FIELD

from .result import ValidationReport
from .schema_validator import SchemaValidator
from .power_checks import power_connection_issues
from ..schema_registry import SchemaRegistry
from ..errors import ContractValidationError, ConfigurationError
from ..storage.json_codec import strict_json_loads
from .config import (RobotStateValidationSettings, load_robot_state_validation_document,
                     robot_state_validation_settings_from_document)
from .checks import CheckRunner
from .robot_state_checks import (robot_state_check_bindings_from_document, SCHEDULED_BINDINGS,
                                 LOCALIZATION_QUATERNION_BINDING, STOPPED_BASE_VELOCITY_BINDING)

# Load one validated configuration snapshot for all packaged defaults. #
_DEFAULT_CONFIG = load_robot_state_validation_document()
_DEFAULT_VALIDATION_SETTINGS = robot_state_validation_settings_from_document(_DEFAULT_CONFIG)
_DEFAULT_MATH_CHECK_BINDINGS = robot_state_check_bindings_from_document(_DEFAULT_CONFIG)


@dataclass(frozen=True)
class RobotStateProfileContext:
    """
    A validated *offline projection*, not the full robot_profile schema.
    """
    data: Mapping[str, Any]

    @classmethod
    def from_dict(cls, value: Mapping[str, Any], *, schema_validator: SchemaValidator | None = None):
        validator = schema_validator or SchemaValidator()
        report = validator.check(value, 'robot_state_profile_context.schema.json')

        if not report.valid:
            raise ContractValidationError(report)

        # Duplicate mounts #
        declared = value['dynamic_mounts']
        mount_ids = [m['mount_id'] for m in declared]
        if len(mount_ids) != len(set(mount_ids)):
            report.add('context', Severity.ERROR.value, 'PROFILE.DUPLICATE_MOUNT',
                       'Duplicate dynamic mount ID', 'dynamic_mounts', True)

        attachment_grippers = {}
        for mount in declared:
            options = mount['allowed_attachments']
            ids = [a['attachment_id'] for a in options]

            # Duplicate attachements #
            if len(ids) != len(set(ids)):
                report.add('context', Severity.ERROR.value, 'PROFILE.DUPLICATE_ATTACHMENT',
                           f'Duplicate allowed attachment at {mount["mount_id"]}',
                           'dynamic_mounts', True)

            for option in options:
                attachment_id = option['attachment_id']
                gripper_id = option.get('gripper_id')

                # Ids checks #
                if (attachment_id in attachment_grippers) and (attachment_grippers[attachment_id] != gripper_id):
                    report.add('context', Severity.ERROR.value, 'PROFILE.AMBIGUOUS_ATTACHMENT',
                               f'Inconsistent gripper identity for {attachment_id}',
                               'dynamic_mounts', True)

                # Add attachment #
                attachment_grippers[attachment_id] = gripper_id

        # Powers #
        power_ids = [src['power_id'] for src in value.get('power_sources', [])]
        consumers = {'base'} if value['subsystems']['mobile_base'] else set()
        consumers.update(value['subsystems']['manipulators'])
        for code, message, path in power_connection_issues(
                power_ids, consumers, value.get('supply_connections', []),
                source_path='power_sources', connections_path='supply_connections'):
            report.add('context', Severity.ERROR.value, code, message, path, True)

        joint_entries = value.get('manipulator_joints', [])
        joint_ids = [entry['manipulator_id'] for entry in joint_entries]

        # Duplicate joints #
        if len(joint_ids) != len(set(joint_ids)):
            report.add('context', Severity.ERROR.value, 'PROFILE.DUPLICATE_JOINT_DECLARATION',
                       'Duplicate manipulator joint configuration', 'manipulator_joints', True)

        # Manipulators joints actually exist #
        if not set(joint_ids).issubset(set(value['subsystems']['manipulators'])):
            report.add('context', Severity.ERROR.value, 'PROFILE.UNDECLARED_MANIPULATOR_JOINTS',
                       'Joint definitions must belong to declared manipulators',
                       'manipulator_joints', True)

        crane_joint_entries = value.get('crane_joints', [])
        crane_ids = [item['crane_id'] for item in crane_joint_entries]
        if len(crane_ids) != len(set(crane_ids)) or not set(crane_ids).issubset(
                set(value['subsystems'].get('cranes', []))):
            report.add('context', Severity.ERROR.value, 'PROFILE.CRANE_JOINT_INVENTORY',
                       'Crane joint definitions must belong to unique declared cranes',
                       'crane_joints', True)
        if not report.valid:
            raise ContractValidationError(report)

        # Return data # 
        return cls(deepcopy(value))

    @classmethod
    def from_profile(cls, profile: Mapping[str, Any], *,
                     schema_validator: SchemaValidator | None = None):
        """Project a validated full robot profile; no map or sensor health inference.

        Fixed grippers are declared as physical inventory, while only explicit
        changeable mounts may appear in runtime attachment state. A missing
        joint inventory remains unknown and is not filled with invented names.
        """
        validator = schema_validator or SchemaValidator()
        from .robot_profile_validator import RobotProfileValidator
        report = RobotProfileValidator(schema_validator=validator).check(profile)
        if not report.valid:
            raise ContractValidationError(report)

        subsystems = profile['subsystems']
        manipulator = subsystems.get('manipulator')
        crane = subsystems.get('crane')
        grippers = [attachment_id for attachment_id, attachment in profile['attachments'].items()
                    if attachment['type'] == 'parallel_gripper' and
                    'end_effector' in attachment['roles']]
        power = profile.get('power_system') or {}
        sources = ([{'power_id': battery['battery_id'], 'supply_type': 'BATTERY'}
                    for battery in power.get('battery_packs', [])] +
                   [{'power_id': source['source_id'], 'supply_type': 'EXTERNAL'}
                    for source in power.get('external_power_sources', [])])
        data: dict[str, Any] = {
            'context_version': '1.3' if crane else '1.2',
            'kind': 'ROBOT_STATE_PROFILE_CONTEXT',
            'robot_id': profile['robot_id'],
            'profile_revision': profile['profile_revision'],
            'subsystems': {
                'mobile_base': 'base' in subsystems,
                'manipulators': [manipulator['manipulator_id']] if manipulator else [],
                'grippers': grippers,
            },
            'dynamic_mounts': [],
        }
        if crane:
            data['subsystems']['cranes'] = [crane['crane_id']]
            data['crane_joints'] = [{
                'crane_id': crane['crane_id'],
                'joint_definitions': deepcopy(crane['joint_definitions']),
            }]
        if sources:
            data['power_sources'] = sources
        if power.get('supply_connections'):
            data['supply_connections'] = deepcopy(power['supply_connections'])
        if manipulator and manipulator.get('joint_names'):
            data['manipulator_joints'] = [{
                'manipulator_id': manipulator['manipulator_id'],
                'joint_names': manipulator['joint_names'],
            }]
        return cls.from_dict(data, schema_validator=validator)

    @classmethod
    def load(cls, path: str | Path):
        return cls.from_dict(strict_json_loads(Path(path).read_text(encoding='utf-8')))


@dataclass(frozen=True)
class StateContext:
    expected_robot_id: RobotId | None = None
    profile: RobotStateProfileContext | None = None

    now: datetime | None = None
    max_age_s: float | None = None
    max_future_skew_s: float = _DEFAULT_VALIDATION_SETTINGS.max_future_skew_s

    previous: Mapping[str, Any] | None = None # For sequence

    stopped_linear_tolerance_mps: float = _DEFAULT_VALIDATION_SETTINGS.stopped_linear_tolerance_mps
    stopped_angular_tolerance_radps: float = _DEFAULT_VALIDATION_SETTINGS.stopped_angular_tolerance_radps

    # Only when explicitly evaluating observation provenance/freshness #
    require_fresh_observations: bool = False
    max_observation_age_s: float | None = None

    # Only for explicit admission/operation checks. Requires registered joint lists #
    require_complete_joint_positions: bool = False

    stopped_joint_linear_tolerance_mps: float = _DEFAULT_VALIDATION_SETTINGS.stopped_joint_linear_tolerance_mps
    stopped_joint_angular_tolerance_radps: float = _DEFAULT_VALIDATION_SETTINGS.stopped_joint_angular_tolerance_radps

    @classmethod
    def from_settings(cls, settings: RobotStateValidationSettings | None = None,
                      **overrides: Any) -> 'StateContext':
        """Use one loaded settings snapshot, then validate explicit call overrides."""
        values = asdict(settings if settings is not None else _DEFAULT_VALIDATION_SETTINGS)
        values.update(overrides)
        return cls(**values)

    def __post_init__(self):
        for name in ('max_age_s', 'max_future_skew_s', 'stopped_linear_tolerance_mps',
                     'stopped_angular_tolerance_radps', 'max_observation_age_s',
                     'stopped_joint_linear_tolerance_mps', 'stopped_joint_angular_tolerance_radps'):
            value = getattr(self, name)
            if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))
                                      or not isfinite(value) or value < 0):
                raise ValueError(f'{name} must be finite and nonnegative')

        if self.now is not None and (self.now.tzinfo is None or self.now.utcoffset() is None):
            raise ValueError('now must have timezone')

        if self.max_age_s is not None and self.now is None:
            raise ConfigurationError('max_age_s requires an explicit reference time (now)')

        if self.max_observation_age_s is not None and not self.require_fresh_observations:
            raise ConfigurationError('max_observation_age_s requires require_fresh_observations=True')

        if self.max_observation_age_s is not None and self.now is None:
            raise ConfigurationError('max_observation_age_s requires an explicit reference time (now)')

        if self.require_fresh_observations and (self.max_observation_age_s is None or self.now is None):
            raise ConfigurationError('now and max_observation_age_s required when checking observation freshness')


class RobotStateValidator:
    """
    Validate robot-state structure, consistency, context, and timestamps.

    Each private _check_* method adds findings to the report provided by check().
    Validators do not authorize task execution or command the robot.
    """

    def __init__(self, schema_validator: SchemaValidator | None = None, *,
                 schemas: SchemaRegistry | None = None,
                 validation_config_path: str | Path | None = None):
        if schema_validator is not None and schemas is not None and schema_validator.schemas is not schemas:
            raise ConfigurationError('Schema validator and registry must agree')
        self.schema_validator = schema_validator if schema_validator is not None else SchemaValidator(schemas)
        if validation_config_path is None:
            self.validation_settings = _DEFAULT_VALIDATION_SETTINGS
            bindings = _DEFAULT_MATH_CHECK_BINDINGS
        else:
            # One read guarantees tolerances and bindings use the same file revision. #
            config = load_robot_state_validation_document(validation_config_path)
            self.validation_settings = robot_state_validation_settings_from_document(config)
            bindings = robot_state_check_bindings_from_document(config)
        self.mathematical_checks = CheckRunner(bindings)

    def make_context(self, **overrides: Any) -> StateContext:
        """Share the validator's effective defaults with models and resolution."""
        return StateContext.from_settings(self.validation_settings, **overrides)

    @staticmethod
    def _issue(report: ValidationReport, stage: str, severity: str, code: str,
               message: str, path: str = '', blocking: bool = False) -> None:
        """
        Append one finding. Passing report explicitly avoids shared mutable state.
        """
        report.add(stage, severity, code, message, path, blocking)

    def check(self, state: Mapping[str, Any], *, context: StateContext | None = None) -> ValidationReport:
        """
        Run structural checks first, followed by independent validation stages.
        """
        report = self.schema_validator.check(state, 'robot_state.schema.json')
        if not report.valid:
            return report

        # An explicit context overrides YAML defaults for context-specific checks. #
        context = context if context is not None else self.make_context()
        assert isinstance(state, dict)

        # NOTE: Keep the order of findings identical to the original implementation #

        self._check_identity_and_subsystems(state, context, report)
        self._check_power(state, context, report)

        dynamic_grippers = self._check_attachments(state, context, report)
        self._check_grippers(state, context, dynamic_grippers, report)

        self._check_subsystem_identifiers(state, report)

        self._check_manipulator_joints(state, context, report)
        self._check_crane_joints(state, context, report)
        self._check_mobile_base(state, context, report)
        # Additional approved YAML bindings run only after structural validation. #
        self.mathematical_checks.run_extensions(
            state, context=context, report=report, excluded_bindings=SCHEDULED_BINDINGS)

        self._check_faults_and_estop(state, report)
        self._check_operational_readiness(state, report)

        timestamp = self._check_snapshot_timestamp(state, context, report)
        if timestamp is None:
            return report

        self._check_observation_timestamps(state, context, timestamp, report)
        self._check_snapshot_ordering(state, context, timestamp, report)

        return report

    def _check_identity_and_subsystems(self, state: Mapping[str, Any],
                                       context: StateContext, report: ValidationReport) -> None:
        """
        Match robot identity, profile revision, base, and manipulator inventory.
        """

        # Context #
        if context.expected_robot_id is not None and state[ROBOT_ID_FIELD] != context.expected_robot_id:
            self._issue(report, 'context', Severity.ERROR.value, 'STATE.ROBOT_ID_MISMATCH',
                        'Unexpected robot_id', ROBOT_ID_FIELD, True)

        # Profile #
        subs = state['subsystems']
        if context.profile is not None:
            p = context.profile.data
            if p[PROFILE_REVISION_FIELD] != state[PROFILE_REVISION_FIELD]:
                self._issue(report, 'context', Severity.ERROR.value, 'STATE.PROFILE_REVISION_MISMATCH',
                            'State bound to different profile revision', PROFILE_REVISION_FIELD, True)

            if p[ROBOT_ID_FIELD] != state[ROBOT_ID_FIELD]:
                self._issue(report, 'context', Severity.ERROR.value, 'STATE.PROFILE_ID_MISMATCH',
                            'Profile belongs to another robot', ROBOT_ID_FIELD, True)

            # Base and/or manipulator according to profile #
            want = p['subsystems']
            if ('mobile_base' in subs) != want['mobile_base']:
                self._issue(report, 'context', Severity.ERROR.value, 'STATE.BASE_APPLICABILITY',
                            'Mobile base presence disagrees with declared profile',
                            'subsystems.mobile_base', True)

            actual = {x['manipulator_id'] for x in subs.get('manipulators', [])}
            expected = set(want['manipulators'])
            if actual != expected:
                self._issue(report, 'context', Severity.ERROR.value, 'STATE.SUBSYSTEM_APPLICABILITY',
                            f'manipulators: expected {sorted(expected)}, received {sorted(actual)}',
                            'subsystems.manipulators', True)

            crane_ids = {item['crane_id'] for item in subs.get('cranes', [])}
            declared_cranes = set(want.get('cranes', []))
            if crane_ids != declared_cranes:
                self._issue(report, 'context', Severity.ERROR.value, 'STATE.CRANE_APPLICABILITY',
                            f'cranes: expected {sorted(declared_cranes)}, received {sorted(crane_ids)}',
                            'subsystems.cranes', True)

    def _check_power(self, state: Mapping[str, Any], context: StateContext,
                     report: ValidationReport) -> None:
        """
        Validate optional reported power inventory against the profile and itself.
        """

        # Absence is schema-valid, but must never be interpreted as healthy power #
        power = state.get('power')
        if power is None:
            return

        entries = power['sources']
        ids = [item['power_id'] for item in entries]
        if len(ids) != len(set(ids)):
            self._issue(report, 'semantic', Severity.ERROR.value, 'STATE.DUPLICATE_POWER_ID',
                        'Duplicate reported power source ID', 'power.sources', True)

        # Profile #
        if context.profile is not None:
            expected_sources = {item['power_id']: item['supply_type']
                                for item in context.profile.data.get('power_sources', [])}

            reported = {item['power_id']: item['supply_type'] for item in entries}
            if set(reported) != set(expected_sources):
                self._issue(report, 'context', Severity.ERROR.value, 'STATE.POWER_SOURCE_SET',
                            f'Power IDs expected {sorted(expected_sources)}, received {sorted(reported)}',
                            'power.sources', True)

            for i, source in enumerate(entries):
                declared = expected_sources.get(source['power_id'])
                if declared is not None and declared != source['supply_type']:
                    self._issue(report, 'context', Severity.ERROR.value, 'STATE.POWER_TYPE_MISMATCH',
                                'Power source type disagrees with registered profile',
                                f'power.sources.{i}.supply_type', True)

        if power['status'] == PowerStatus.OK.value and any(item['status'] == PowerStatus.CRITICAL.value for item in entries):
            self._issue(report, 'semantic', Severity.ERROR.value, 'STATE.POWER_SUMMARY_CONFLICT',
                        'Overall power OK contradicts reported CRITICAL source',
                        'power.status', True)

        if any(item['status'] == PowerStatus.UNKNOWN.value for item in entries) or power['status'] == PowerStatus.UNKNOWN.value:
            self._issue(report, 'semantic', Severity.UNKNOWN.value, 'STATE.POWER_UNVERIFIED',
                        'Power health is not fully established; admission must independently check required supplies',
                        'power.status')

    def _check_attachments(self, state: Mapping[str, Any], context: StateContext,
                           report: ValidationReport) -> set[str]:
        """
        Check dynamic mounts/attachments, and collect grippers supplied by tools.
        """
        # Fixed equipment comes from the profile, not runtime attachment reports.
        mounts = state.get('attachments', [])
        mount_ids = [entry['mount_id'] for entry in mounts]
        if len(mount_ids) != len(set(mount_ids)):
            self._issue(report, 'semantic', Severity.ERROR.value, 'STATE.DUPLICATE_MOUNT',
                        'Multiple reports for one mount', 'attachments', True)

        attached_ids = [entry['attachment_id'] for entry in mounts if entry['status'] == AttachmentStatus.ATTACHED.value]
        if len(attached_ids) != len(set(attached_ids)):
            self._issue(report, 'semantic', Severity.ERROR.value, 'STATE.DUPLICATE_ATTACHED_EQUIPMENT',
                        'One physical attachment cannot occupy two mounts at once',
                        'attachments', True)

        expected_dynamic_grippers: set[str] = set()
        if context.profile is not None:
            declared = context.profile.data['dynamic_mounts']
            declared_mount_ids = [m['mount_id'] for m in declared]

            if len(set(declared_mount_ids)) != len(declared_mount_ids):
                self._issue(report, 'context', Severity.ERROR.value, 'STATE.DUPLICATE_DECLARED_MOUNT',
                            'Duplicate dynamic mount in profile context', 'dynamic_mounts', True)

            by_mount = {m['mount_id']: m for m in declared}
            if set(mount_ids) != set(declared_mount_ids):
                self._issue(report, 'context', Severity.ERROR.value, 'STATE.ATTACHMENT_MOUNT_SET',
                            f'Expected dynamic mounts {sorted(set(declared_mount_ids))}, received {sorted(set(mount_ids))}',
                            'attachments', True)

            for i, entry in enumerate(mounts):
                desc = by_mount.get(entry['mount_id'])
                if desc is None:
                    continue  # Already covered by mount-set mismatch.

                options = desc['allowed_attachments']
                ids = [o['attachment_id'] for o in options]
                if len(ids) != len(set(ids)):
                    self._issue(report, 'context', Severity.ERROR.value, 'STATE.DUPLICATE_ALLOWED_ATTACHMENT',
                                'Duplicate registered attachment ID at mount', 'dynamic_mounts', True)

                if entry['status'] == AttachmentStatus.ATTACHED.value:
                    matching = next((o for o in options if o['attachment_id'] == entry['attachment_id']), None)
                    if matching is None:
                        self._issue(report, 'context', Severity.ERROR.value, 'STATE.ATTACHMENT_NOT_ALLOWED',
                                    'Attachment not registered/compatible with this mount',
                                    f'attachments.{i}.attachment_id', True)
                    elif 'gripper_id' in matching:
                        expected_dynamic_grippers.add(matching['gripper_id'])

        for i, entry in enumerate(mounts):
            if entry['status'] == AttachmentStatus.UNKNOWN.value:
                self._issue(report, 'semantic', Severity.UNKNOWN.value, 'STATE.ATTACHMENT_UNKNOWN',
                            'Reported attachment identity is unknown; not EMPTY',
                            f'attachments.{i}.status')

        return expected_dynamic_grippers

    def _check_grippers(self, state: Mapping[str, Any], context: StateContext,
                        expected_dynamic_grippers: set[str], report: ValidationReport) -> None:
        """
        Compare runtime grippers with fixed and attached-tool grippers.
        """
        if context.profile is not None:
            static_grippers = set(context.profile.data['subsystems']['grippers'])
            subs = state['subsystems']

            actual_grippers = {item['gripper_id'] for item in subs.get('grippers', [])}
            required_grippers = static_grippers | expected_dynamic_grippers

            if actual_grippers != required_grippers:
                self._issue(report, 'context', Severity.ERROR.value, 'STATE.GRIPPER_APPLICABILITY',
                            f'Expected gripper states {sorted(required_grippers)}, received {sorted(actual_grippers)}',
                            'subsystems.grippers', True)

    def _check_subsystem_identifiers(self, state: Mapping[str, Any],
                                     report: ValidationReport) -> None:
        """
        Reject duplicate manipulator and gripper IDs in state arrays.
        """
        subs = state['subsystems']
        for key, itemkey in (('manipulators', 'manipulator_id'), ('grippers', 'gripper_id'),
                             ('cranes', 'crane_id')):
            vals = [x[itemkey] for x in subs.get(key, [])]
            if len(set(vals)) != len(vals):
                self._issue(report, 'semantic', Severity.ERROR.value, 'STATE.DUPLICATE_SUBSYSTEM_ID',
                            f'Duplicate {itemkey}', f'subsystems.{key}', True)

    def _check_manipulator_joints(self, state: Mapping[str, Any], context: StateContext,
                                  report: ValidationReport) -> None:
        """
        Check joint identity, requested position completeness, and stopped speed.
        """
        subs = state['subsystems']
        expected_joint_lists = {}
        if context.profile is not None:
            expected_joint_lists = {
                item['manipulator_id']: set(item['joint_names'])
                for item in context.profile.data.get('manipulator_joints', [])
            }

        if context.require_complete_joint_positions and context.profile is None:
            self._issue(report, 'context', Severity.UNKNOWN.value, 'STATE.JOINT_PROFILE_REQUIRED',
                        'Joint completeness cannot be checked without a registered profile context',
                        'subsystems.manipulators', True)

        for m in subs.get('manipulators', []):
            names = [x['joint_name'] for x in m.get('joints', [])]
            if len(set(names)) != len(names):
                self._issue(report, 'semantic', Severity.ERROR.value, 'STATE.DUPLICATE_JOINT',
                            'Duplicate joint name in one manipulator', 'subsystems.manipulators', True)

            # Identity is checked whenever declared; completeness is operation-dependent #
            declared_names = expected_joint_lists.get(m['manipulator_id'])
            if declared_names is not None:
                unregistered = set(names) - declared_names
                if unregistered:
                    self._issue(report, 'context', Severity.ERROR.value, 'STATE.UNREGISTERED_JOINT',
                                f'Joint IDs not declared for {m["manipulator_id"]}: {sorted(unregistered)}',
                                f'subsystems.manipulators.{m["manipulator_id"]}.joints', True)

            # If positions are required #
            if context.require_complete_joint_positions:
                expected_names = expected_joint_lists.get(m['manipulator_id'])
                path = f'subsystems.manipulators.{m["manipulator_id"]}.joints'
                if not expected_names:
                    self._issue(report, 'context', Severity.UNKNOWN.value, 'STATE.JOINT_CONFIGURATION_UNAVAILABLE',
                                'Registered joint-name configuration is unavailable', path, True)
                elif m['joint_state_status'] != ObservationStatus.KNOWN.value:
                    self._issue(report, 'runtime', Severity.UNKNOWN.value, 'STATE.JOINT_POSITIONS_UNAVAILABLE',
                                'Complete joint positions are required but state is UNKNOWN', path, True)
                else:
                    actual_names = set(names)
                    if actual_names != expected_names or any('position' not in x for x in m['joints']):
                        self._issue(report, 'runtime', Severity.UNKNOWN.value, 'STATE.JOINT_POSITION_COVERAGE',
                                    f'Required position samples for all configured joints '
                                    f'{sorted(expected_names)}; reported {sorted(actual_names)}', path, True)
            # Still moves #
            if m['motion_state'] == MotionState.STOPPED.value and m['joint_state_status'] == ObservationStatus.KNOWN.value:
                limits = {
                    JointVelocityUnit.M_PER_S.value: context.stopped_joint_linear_tolerance_mps,
                    JointVelocityUnit.RAD_PER_S.value: context.stopped_joint_angular_tolerance_radps,
                }
                if any(abs(x['velocity']) > limits[x['velocity_unit']]
                       for x in m['joints'] if 'velocity' in x):
                    self._issue(report, 'semantic', Severity.ERROR.value, 'STATE.STOPPED_JOINT_MOVING',
                                'Manipulator STOPPED conflicts with reported joint speed',
                                'subsystems.manipulators', True)

    def _check_crane_joints(self, state: Mapping[str, Any], context: StateContext,
                            report: ValidationReport) -> None:
        """Check recorded crane joints against their declared physical types."""
        declared = {}
        if context.profile is not None:
            declared = {entry['crane_id']: {joint['joint_name']: joint for joint in entry['joint_definitions']}
                        for entry in context.profile.data.get('crane_joints', [])}
        for crane in state['subsystems'].get('cranes', []):
            path = f'subsystems.cranes.{crane["crane_id"]}.joints'
            entries = crane.get('joints', [])
            names = [joint['joint_name'] for joint in entries]
            if len(names) != len(set(names)):
                self._issue(report, 'semantic', Severity.ERROR.value, 'STATE.DUPLICATE_CRANE_JOINT',
                            'Duplicate crane joint observation', path, True)
            expected = declared.get(crane['crane_id'])
            if expected is not None:
                for joint in entries:
                    definition = expected.get(joint['joint_name'])
                    if definition is None or definition['joint_type'] != joint['joint_type']:
                        self._issue(report, 'context', Severity.ERROR.value, 'STATE.CRANE_JOINT_MISMATCH',
                                    f'Undeclared or mismatched crane joint {joint["joint_name"]}', path, True)
                if context.require_complete_joint_positions:
                    if (crane['joint_state_status'] != 'KNOWN' or set(names) != set(expected) or
                            any('position' not in joint for joint in entries)):
                        self._issue(report, 'runtime', Severity.UNKNOWN.value, 'STATE.CRANE_JOINT_COVERAGE',
                                    'Complete crane joint positions required but unavailable', path, True)
            if crane['motion_state'] == 'STOPPED' and crane['joint_state_status'] == 'KNOWN':
                limits = {'M_PER_S': context.stopped_joint_linear_tolerance_mps,
                          'RAD_PER_S': context.stopped_joint_angular_tolerance_radps}
                if any(abs(joint['velocity']) > limits[joint['velocity_unit']]
                       for joint in entries if 'velocity' in joint):
                    self._issue(report, 'semantic', Severity.ERROR.value, 'STATE.STOPPED_CRANE_MOVING',
                                'Crane STOPPED conflicts with measured joint speed', path, True)

    def _check_mobile_base(self, state: Mapping[str, Any], context: StateContext,
                           report: ValidationReport) -> None:
        """
        Check localization and stopped velocity without inferring map identity.
        """
        base = state['subsystems'].get('mobile_base')
        if not base:
            return

        loc = base['localization']
        # Reviewed quaternion invariant (bound by validation_config/checks/robot_state.yaml). #
        self.mathematical_checks.run_one(
            LOCALIZATION_QUATERNION_BINDING, state, context=context, report=report)

        if loc['status'] in (LocalizationStatus.LOST.value, LocalizationStatus.UNKNOWN.value) and 'pose' in loc:
            self._issue(report, 'semantic', Severity.ERROR.value, 'STATE.POSE_WITHOUT_LOCALIZATION',
                        'Current pose must be removed when localization is LOST/UNKNOWN',
                        'subsystems.mobile_base.localization.pose', True)

        # Preserve original STOPPED findings and StateContext tolerances. #
        self.mathematical_checks.run_one(
            STOPPED_BASE_VELOCITY_BINDING, state, context=context, report=report)

        if state['operational_state'] == OperationalState.READY.value and loc['status'] in (LocalizationStatus.LOST.value, LocalizationStatus.UNKNOWN.value):
            self._issue(report, 'semantic', Severity.WARNING.value, 'STATE.READY_WITHOUT_LOCALIZATION',
                        'READY does not prove navigation ready',
                        'subsystems.mobile_base.localization.status')

    def _check_faults_and_estop(self, state: Mapping[str, Any],
                                report: ValidationReport) -> None:
        """
        Check fault reporting consistency and suspicious motion during ESTOP.
        """
        faults = state['faults']
        if faults['status'] == ObservationStatus.KNOWN.value:
            codes = [x['code'] for x in faults['active']]

            if len(set(codes)) != len(codes):
                self._issue(report, 'semantic', Severity.ERROR.value, 'STATE.DUPLICATE_FAULT',
                            'Duplicate active fault code', 'faults.active', True)

            if state['operational_state'] == OperationalState.READY.value and any(x['severity'] == FaultSeverity.CRITICAL.value for x in faults['active']):
                self._issue(report, 'semantic', Severity.WARNING.value, 'STATE.READY_WITH_CRITICAL_FAULT',
                            'READY despite critical fault', 'faults')
        else:
            self._issue(report, 'semantic', Severity.UNKNOWN.value, 'STATE.FAULTS_UNOBSERVED',
                        'Fault status is unknown, not equivalent to no faults', 'faults.status')

        # Vels should be zero during ESTOP #
        if state['operational_state'] == OperationalState.ESTOP.value:
            base = state['subsystems'].get('mobile_base')
            if base and base['motion_state'] == MotionState.MOVING.value:
                self._issue(report, 'semantic', Severity.WARNING.value, 'STATE.ESTOP_WHILE_MOVING',
                            'ESTOP active but base motion remains detected',
                            'subsystems.mobile_base.motion_state')

            if any(arm['motion_state'] == MotionState.MOVING.value for arm in state['subsystems'].get('manipulators', [])):
                self._issue(report, 'semantic', Severity.WARNING.value, 'STATE.ESTOP_ARM_MOVING',
                            'ESTOP active but manipulator motion remains detected',
                            'subsystems.manipulators')

    def _check_operational_readiness(self, state: Mapping[str, Any],
                                     report: ValidationReport) -> None:
        """Detect controller/readiness contradictions without claiming task admission."""
        subs = state['subsystems']
        controllers = []
        motion = []
        base = subs.get('mobile_base')
        if base:
            controllers.append(base['control_state'])
            motion.append(base['motion_state'])
        for name in ('manipulators', 'grippers', 'cranes'):
            for subsystem in subs.get(name, []):
                controllers.append(subsystem['control_state'])
                if 'motion_state' in subsystem:
                    motion.append(subsystem['motion_state'])

        operational = state['operational_state']
        if operational == OperationalState.READY.value and controllers and all(
                control == 'DISABLED' for control in controllers):
            self._issue(report, 'semantic', Severity.WARNING.value,
                        'STATE.READY_ALL_CONTROLLERS_DISABLED',
                        'READY reported while every declared controller is DISABLED; '
                        'check supported capabilities and task readiness',
                        'operational_state')
        if operational == OperationalState.STANDBY.value and any(
                item == MotionState.MOVING.value for item in motion):
            self._issue(report, 'semantic', Severity.ERROR.value,
                        'STATE.STANDBY_WITH_MOTION',
                        'STANDBY conflicts with reported subsystem motion',
                        'operational_state', True)

    def _check_snapshot_timestamp(self, state: Mapping[str, Any], context: StateContext,
                                  report: ValidationReport) -> datetime | None:
        """
        Parse snapshot time and check future skew and optional maximum age.
        """
        try:
            timestamp = parse_timestamp(state['timestamp'])
        except ValueError:
            self._issue(report, 'context', Severity.ERROR.value, 'STATE.BAD_TIMESTAMP',
                        'Timezone-aware timestamp required', 'timestamp', True)
            return None

        if context.now is not None:
            now = context.now.astimezone(timezone.utc)
            if timestamp > now + timedelta(seconds=context.max_future_skew_s):
                self._issue(report, 'runtime', Severity.ERROR.value, 'STATE.FUTURE_TIMESTAMP',
                            'Snapshot in future', 'timestamp', True)

            if context.max_age_s is not None and timestamp < now - timedelta(seconds=context.max_age_s):
                self._issue(report, 'runtime', Severity.UNKNOWN.value, 'STATE.STALE_SNAPSHOT',
                            'Snapshot is stale', 'timestamp', True)

        return timestamp

    def _check_observation_timestamp(self, node: Mapping[str, Any], path: str,
                                     context: StateContext, timestamp: datetime,
                                     report: ValidationReport) -> None:
        """
        Check one reported observation's timestamp and optional freshness.
        """
        when = node.get('observed_at')
        if when is None:
            if context.require_fresh_observations:
                self._issue(report, 'runtime', Severity.UNKNOWN.value, 'STATE.OBSERVATION_TIME_MISSING',
                            'No source observation time', '.'.join([path, 'observed_at']), True)
            return

        try:
            t = parse_timestamp(when)
        except ValueError:
            self._issue(report, 'runtime', Severity.ERROR.value, 'STATE.INVALID_OBSERVATION_TIME',
                        'Invalid observation timestamp', path, True)
            return

        if t > timestamp + timedelta(seconds=context.max_future_skew_s):
            self._issue(report, 'runtime', Severity.ERROR.value, 'STATE.OBSERVATION_AFTER_SNAPSHOT',
                        'Observation occurs after snapshot', '.'.join([path, 'observed_at']), True)

        if context.require_fresh_observations and context.now is not None:
            if t < context.now.astimezone(timezone.utc) - timedelta(seconds=context.max_observation_age_s):
                self._issue(report, 'runtime', Severity.UNKNOWN.value, 'STATE.STALE_OBSERVATION',
                            'Observation too old', '.'.join([path, 'observed_at']), True)

    def _check_observation_timestamps(self, state: Mapping[str, Any], context: StateContext,
                                      timestamp: datetime, report: ValidationReport) -> None:
        """
        Apply observation-time checks to the same reported sources as before.
        """
        mounts = state.get('attachments', [])
        for idx, entry in enumerate(mounts):
            if entry['status'] != AttachmentStatus.UNKNOWN.value or 'observed_at' in entry:
                self._check_observation_timestamp(entry, f'attachments.{idx}', context, timestamp, report)

        subs = state['subsystems']
        base = subs.get('mobile_base')
        if base:
            self._check_observation_timestamp(base['localization'],
                                              'subsystems.mobile_base.localization', context, timestamp, report)

            if 'velocity' in base and base['velocity']['status'] == ObservationStatus.KNOWN.value:
                self._check_observation_timestamp(base['velocity'],
                                                  'subsystems.mobile_base.velocity', context, timestamp, report)

        for key in ('manipulators', 'grippers', 'cranes'):
            for idx, entry in enumerate(subs.get(key, [])):
                status = entry.get('joint_state_status' if key in ('manipulators', 'cranes') else 'state')
                if status != 'UNKNOWN' or 'observed_at' in entry:
                    self._check_observation_timestamp(entry, f'subsystems.{key}.{idx}',
                                                      context, timestamp, report)

        power = state.get('power')
        if power is not None:
            for idx, source in enumerate(power['sources']):
                self._check_observation_timestamp(source, f'power.sources.{idx}',
                                                  context, timestamp, report)


        faults = state['faults']
        if faults['status'] == ObservationStatus.KNOWN.value or 'observed_at' in faults:
            self._check_observation_timestamp(faults, 'faults', context, timestamp, report)

    def _check_snapshot_ordering(self, state: Mapping[str, Any], context: StateContext,
                                 timestamp: datetime, report: ValidationReport) -> None:
        """
        Reject mismatched, repeated, and out-of-order snapshots.
        """
        prev = context.previous
        if prev is None:
            return

        if prev.get(ROBOT_ID_FIELD) != state[ROBOT_ID_FIELD]:
            self._issue(report, 'ordering', Severity.ERROR.value, 'STATE.PREVIOUS_ID_MISMATCH',
                        'Previous snapshot from another robot', ROBOT_ID_FIELD, True)

        elif (not isinstance(prev.get('sequence'), int)
              or isinstance(prev.get('sequence'), bool)
              or state['sequence'] <= prev['sequence']):
            self._issue(report, 'ordering', Severity.ERROR.value, 'STATE.STALE_SEQUENCE',
                        'Sequence must strictly increase', 'sequence', True)

        try:
            if timestamp < parse_timestamp(prev['timestamp']):
                self._issue(report, 'ordering', Severity.ERROR.value, 'STATE.TIME_REGRESSION',
                            'Timestamp regressed', 'timestamp', True)

        except (TypeError, ValueError, KeyError):
            self._issue(report, 'ordering', Severity.ERROR.value, 'STATE.INVALID_PREVIOUS_TIMESTAMP',
                        'Previous snapshot timestamp invalid', 'timestamp', True)
