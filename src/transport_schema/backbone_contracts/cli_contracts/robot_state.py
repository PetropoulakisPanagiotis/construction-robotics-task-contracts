"""
Robot-state implementation behind the generic Backbone CLI dispatcher.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..types.enums import SnapshotOutcome
from ..constants import PROFILE_REVISION_FIELD, ROBOT_ID_FIELD

from ..models.robot_state import RobotState
from ..resolution import ResolutionEngine, TrustedSources, load_policy_selection
from ..resolution.config import registered_policy_modules
from ..storage.json_store import JsonStore, strict_json_loads
from ..storage.profile_repository import ProfileRepository
from ..validation.robot_state_validator import (
    RobotStateValidator,
    StateContext,
    RobotStateProfileContext,
)
from ..validation.snapshot_decision import decide_snapshot
from .base import CliResult, ContractCliHandler, parse_cli_value


# ROBOT-STATE CLI HANDLER: document-specific switches and offline operations.    #
# The shared dispatcher owns command routing; this handler owns state semantics. #
class RobotStateCliHandler(ContractCliHandler):
    """CLI-specific robot-state options and semantics; no generic fake support."""

    contract_type = 'robot_state'

    def validation_context(self, args: argparse.Namespace):
        profile = (RobotStateProfileContext.load(args.profile)
                   if getattr(args, 'profile', None) else None)
        return RobotStateValidator(), StateContext(profile=profile), 'ROBOT_STATE_VALIDATOR'

    # Register only options supported by the selected robot-state command. #
    def add_arguments(self, command: str, parser: argparse.ArgumentParser) -> None:
        if command in ('validate', 'resolve', 'resolve-fields', 'set', 'delete', 'patch', 'save', 'restore'):
            parser.add_argument('--profile', type=Path)
        if command in ('validate', 'resolve', 'resolve-fields'):
            parser.add_argument('--registry-root', type=Path)
        if command == 'delete':
            parser.add_argument('field')
            parser.add_argument('--output', type=Path)
        if command == 'patch':
            parser.add_argument('patch_file', type=Path)
            parser.add_argument('--output', type=Path)
            parser.add_argument('--dry-run', action='store_true')

        if command == 'validate':
            parser.add_argument('--expected-robot-id')
            parser.add_argument('--now')
            parser.add_argument('--max-age', type=float)
            parser.add_argument('--require-fresh-observations', action='store_true')
            parser.add_argument('--max-observation-age', type=float)
        elif command in ('resolve', 'resolve-fields'):
            parser.add_argument(
                '--mode',
                choices=sorted(registered_policy_modules()),
                default=None,
                help='Global default mode; ASSISTED without a policy selection',
            )
            parser.add_argument(
                '--policy-selection', type=Path,
                help='Two-level policy-selection YAML (its default is authoritative)',
            )
            parser.add_argument('--include-optional', action='store_true',
                                help='Attempt approved completion of optional metadata')
            parser.add_argument('--sources-config', type=Path)
            parser.add_argument('--defaults-config', type=Path)

    # Execute offline validation/resolution, or transactional read/edit commands. #
    # Returns CliResult(exit_code, output); never issues robot motion commands.   #
    def execute(self, command: str, args: argparse.Namespace) -> CliResult:
        # Bind an optional explicit profile to the operation's validation context. #
        validator, context, _ = self.validation_context(args)
        profile = context.profile

        if command in ('validate', 'resolve', 'resolve-fields'):
            state = strict_json_loads(args.path.read_text(encoding='utf-8'))

            # RESOLVE: apply approved sources/rules under the selected policy. #
            if command in ('resolve', 'resolve-fields'):
                sources = (
                    TrustedSources(
                        sources_path=args.sources_config,
                        defaults_path=args.defaults_config,
                    )
                    if args.sources_config or args.defaults_config else None
                )
                selection = (load_policy_selection(args.policy_selection)
                             if args.policy_selection else None)
                result = ResolutionEngine(
                    args.mode,
                    trusted_sources=sources,
                    policy_selection=selection,
                    document_type='robot_state',
                ).resolve(state, context=context, registry_root=args.registry_root,
                          include_optional=args.include_optional)
                return CliResult(
                    0 if result.snapshot_outcome == SnapshotOutcome.VALID_SNAPSHOT.value else 2,
                    result.to_dict(),
                )

            # VALIDATE: use the supplied clock or UTC now for freshness checks. #
            now = (
                datetime.fromisoformat(args.now.replace('Z', '+00:00')) if args.now
                else datetime.now(timezone.utc)
                if (args.max_age is not None or args.max_observation_age is not None
                    or args.require_fresh_observations) else None
            )
            context = StateContext(
                profile=profile,
                expected_robot_id=args.expected_robot_id,
                now=now,
                max_age_s=args.max_age,
                require_fresh_observations=(
                    args.require_fresh_observations
                    or args.max_observation_age is not None
                ),
                max_observation_age_s=args.max_observation_age,
            )

            # Registered validation must match the state's exact profile revision. #
            if args.registry_root is not None:
                matched = ProfileRepository(args.registry_root).revision(
                    state[ROBOT_ID_FIELD], state[PROFILE_REVISION_FIELD],
                )
                if profile is not None and profile.data != matched.data:
                    raise ValueError('Explicit profile and exact registered revision disagree')
                context = StateContext(**{**context.__dict__, 'profile': matched})

            report = validator.check(state, context=context)
            return CliResult(
                0 if report.valid else 2,
                {**report.to_dict(), 'snapshot_outcome': decide_snapshot(report)},
            )

        # GET: return a field without changing the offline document. #
        if command == 'get':
            state = RobotState.load(args.path)
            value = state.require_value(args.field)
            if isinstance(value, str) and not args.json:
                return CliResult(0, value)

            # Preserve --json representation even when the value is a JSON string. #
            return CliResult(0, json.dumps(value, indent=2, allow_nan=False))

        # SET: validate an edited candidate before atomic storage. #
        if command == 'set':
            value = parse_cli_value(
                args.value,
                force_json=args.json,
                force_string=args.string,
            )
            if args.output is None:
                from ..storage.document_snapshots import DocumentSnapshots
                backups = DocumentSnapshots('robot_state', validator, context=context)
                JsonStore(RobotStateValidator()).edit(
                    args.path,
                    {args.field: value},
                    model_cls=RobotState,
                    create=args.create,
                    context=context, before_write=backups.snapshot_locked,
                )
                return CliResult(0, f'Edited offline document: {args.path}')

            if args.output.resolve() == args.path.resolve():
                raise ValueError('Omit --output for in-place edit')

            state = RobotState.load(args.path, context=context)
            state.update({args.field: value}, context=context, create=args.create)
            state.save(args.output, context=context)
            
            return CliResult(0, f'Saved offline document: {args.output}')

        if command == 'delete':
            from ..storage.document_snapshots import DocumentSnapshots
            backups = DocumentSnapshots('robot_state', validator, context=context)
            if args.output is None:
                JsonStore(RobotStateValidator()).delete(
                    args.path, args.field, model_cls=RobotState, context=context,
                    before_write=backups.snapshot_locked,
                )
                return CliResult(0, f'Edited offline document: {args.path}')
            if args.output.resolve() == args.path.resolve():
                raise ValueError('Omit --output for in-place edit')
            state = RobotState.load(args.path, context=context)
            state.delete_value(args.field)
            state.save(args.output, context=context)
            return CliResult(0, f'Saved offline document: {args.output}')

        if command == 'patch':
            from ..storage.json_codec import strict_json_value_loads
            from ..storage.document_snapshots import DocumentSnapshots
            operations = strict_json_value_loads(args.patch_file.read_text(encoding='utf-8'))
            backups = DocumentSnapshots('robot_state', validator, context=context)
            candidate = JsonStore(validator).patch(
                args.path, operations, model_cls=RobotState, context=context,
                output=args.output, dry_run=args.dry_run,
                before_write=backups.snapshot_locked,
            )
            return CliResult(0, {'path': str(args.output or args.path),
                                 'operation': 'patch',
                                 'validation_scope': 'ROBOT_STATE_VALIDATOR',
                                 'runtime_admission': 'NOT_ASSESSED',
                                 **({'candidate': candidate} if args.dry_run else {})})

        raise ValueError(f'Unsupported command for robot_state: {command}')
