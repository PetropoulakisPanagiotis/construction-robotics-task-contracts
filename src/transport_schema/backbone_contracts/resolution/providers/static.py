"""
Restricted descriptive defaults; never synthesize measured robot state.
"""
from __future__ import annotations

from typing import Any, Mapping
from pathlib import Path
from string import Formatter

from ...constants import ROBOT_ID_FIELD

from ...base import get_path
from ...storage.registry_paths import safe_identifier
from ..source_types import SourceValue, SourceUnavailable, SourceDiagnostic, SourceSchemaIndex
from ...errors import ConfigurationError
from ..consistency_codes import ConsistencyCode


# NOTE: value is not checked here. Can be not valid by the schema #
def constant(*, definition: Mapping[str, Any], source_id: str, doc: Mapping[str, Any],
             registry_root: Path | str | None, audit_suffix: str) -> SourceValue:

    return SourceValue(definition['value'], f'CONSTANT:{source_id}{audit_suffix}')


def enum_default(*, definition: Mapping[str, Any], source_id: str, doc: Mapping[str, Any],
                 registry_root: Path | str | None, audit_suffix: str) -> SourceValue:

    return SourceValue(definition['value'], f'ENUM_DEFAULT:{source_id}{audit_suffix}')


def template(*, definition: Mapping[str, Any], source_id: str, doc: Mapping[str, Any],
             registry_root: Path | str | None, audit_suffix: str) -> SourceValue:
    try:
        robot_id = safe_identifier(get_path(doc, ROBOT_ID_FIELD))
    except ValueError as exc:
        raise SourceUnavailable('Template requires a valid robot_id') from exc

    return SourceValue(definition['template'].format(robot_id=robot_id),
                       f'TEMPLATE:{source_id}{audit_suffix}')


def validate_template_definition(definition: Mapping[str, Any]) -> None:
    """
    Allow literal text and only {robot_id}; never attributes, indexing or formatting.
    """
    template_text = definition['template']
    try:
        fields = []
        for _literal, field, format_spec, conversion in Formatter().parse(template_text):
            if field is not None:
                if field != ROBOT_ID_FIELD or format_spec or conversion:
                    raise ConfigurationError('Only simple {robot_id} substitution is permitted')

                fields.append(field)

        if not fields:
            raise ConfigurationError('TEMPLATE requires a {robot_id} placeholder')

    except ValueError as exc:
        raise ConfigurationError(f'Malformed template: {exc}') from exc


def audit_constant(definition: Mapping[str, Any], index: SourceSchemaIndex,
                   source_id: str) -> tuple[SourceDiagnostic, ...]:
    if not index.accepts(definition['target_path'], definition['value']):
        return (SourceDiagnostic(ConsistencyCode.SOURCE_CONSTANT_VALUE.value, source_id,
                                 'Constant is incompatible with the target schema'),)
    return ()


def audit_enum_default(definition: Mapping[str, Any], index: SourceSchemaIndex,
                       source_id: str) -> tuple[SourceDiagnostic, ...]:
    if not index.accepts(definition['target_path'], definition['value']):
        return (SourceDiagnostic(ConsistencyCode.SOURCE_ENUM_VALUE.value, source_id,
                                 'Configured UNKNOWN default is no longer allowed by the target schema'),)
    return ()


def audit_template(definition: Mapping[str, Any], index: SourceSchemaIndex,
                   source_id: str) -> tuple[SourceDiagnostic, ...]:
    example = definition['template'].format(robot_id='test_robot')
    if not index.accepts(definition['target_path'], example):
        return (SourceDiagnostic(ConsistencyCode.SOURCE_TEMPLATE_VALUE.value, source_id,
                                 'Template output is incompatible with schema'),)
    return ()
