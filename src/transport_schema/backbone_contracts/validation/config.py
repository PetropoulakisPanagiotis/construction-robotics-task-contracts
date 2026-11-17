"""Validated packaged defaults for offline robot-state checks.

These values interpret reported timestamps and STOPPED status. They are not
verified motion limits or execution/admission permissions. Explicit StateContext
values may override defaults; their existing validation still applies.
"""
from __future__ import annotations

from dataclasses import dataclass, fields
from importlib import resources
from math import isfinite
from pathlib import Path

import yaml

from ..errors import ConfigurationError
from ..schema_registry import SchemaRegistry
from ..yaml_loader import NoDuplicateSafeLoader


@dataclass(frozen=True)
class RobotStateValidationSettings:
    max_future_skew_s: float
    stopped_linear_tolerance_mps: float
    stopped_angular_tolerance_radps: float
    stopped_joint_linear_tolerance_mps: float
    stopped_joint_angular_tolerance_radps: float

    def __post_init__(self) -> None:
        for item in fields(self):
            value = getattr(self, item.name)
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not isfinite(value) or value < 0):
                raise ConfigurationError(f'{item.name} must be finite and nonnegative')


def load_robot_state_validation_document(path: str | Path | None = None) -> dict:
    """Load the single contract YAML and validate all settings/check bindings.

    Paths to custom configurations are supported for reviewed deployments.
    This function validates syntax and structure; the mathematical-check
    loader additionally validates approved IDs and mandatory bindings.
    """
    try:
        raw = (resources.files('validation_config.checks').joinpath('robot_state.yaml').read_text(encoding='utf-8')
               if path is None else Path(path).read_text(encoding='utf-8'))
        obj = yaml.load(raw, Loader=NoDuplicateSafeLoader)
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise ConfigurationError(f'Invalid robot-state validation configuration: {exc}') from exc
    if not isinstance(obj, dict):
        raise ConfigurationError('Robot-state validation configuration must be a mapping')
    errors = SchemaRegistry().validate_errors(obj, 'robot_state_validation_config.schema.json')
    if errors:
        first = errors[0]
        where = '.'.join(map(str, first.absolute_path)) or '<root>'
        raise ConfigurationError(f'Invalid robot-state validation configuration at {where}: {first.message}')
    # The document is shared by general tolerances and mathematical bindings. #
    return obj


def robot_state_validation_settings_from_document(obj: dict) -> RobotStateValidationSettings:
    """Extract finite offline tolerances from an already validated document."""
    values = (obj['timestamp_checks']['max_future_skew_s'],
              obj['motion_checks']['stopped_linear_tolerance_mps'],
              obj['motion_checks']['stopped_angular_tolerance_radps'],
              obj['motion_checks']['stopped_joint_linear_tolerance_mps'],
              obj['motion_checks']['stopped_joint_angular_tolerance_radps'])
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not isfinite(v) for v in values):
        raise ConfigurationError('Robot-state validation tolerances must be finite numeric values')
    return RobotStateValidationSettings(*(float(v) for v in values))


def load_robot_state_validation_settings(path: str | Path | None = None) -> RobotStateValidationSettings:
    """Read offline tolerances from the one robot-state YAML."""
    return robot_state_validation_settings_from_document(load_robot_state_validation_document(path))
