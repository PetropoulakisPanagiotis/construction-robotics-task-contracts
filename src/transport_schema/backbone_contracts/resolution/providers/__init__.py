"""Explicit provider registration; YAML configures instances of these implementations."""
from types import MappingProxyType

from ...errors import ConfigurationError
from ...types.enums import SourceMethod
from ..source_types import ProviderDefinition
from .profile import registry_lookup
from .references import file_lookup
from .static import (constant, enum_default, template, validate_template_definition,
                     audit_constant, audit_enum_default, audit_template)


# Add implementation and hooks together; supported method names derive from this. #
DEFINITIONS = MappingProxyType({
    SourceMethod.REGISTRY_LOOKUP.value: ProviderDefinition(
        SourceMethod.REGISTRY_LOOKUP.value, registry_lookup),
    SourceMethod.FILE_LOOKUP.value: ProviderDefinition(SourceMethod.FILE_LOOKUP.value, file_lookup),
    SourceMethod.CONSTANT.value: ProviderDefinition(
        SourceMethod.CONSTANT.value, constant, audit_definition=audit_constant),
    SourceMethod.ENUM_DEFAULT.value: ProviderDefinition(
        SourceMethod.ENUM_DEFAULT.value, enum_default, audit_definition=audit_enum_default),
    SourceMethod.TEMPLATE.value: ProviderDefinition(
        SourceMethod.TEMPLATE.value, template, validate_template_definition, audit_template),
})
HANDLERS = MappingProxyType({name: entry.handler for name, entry in DEFINITIONS.items()})


def get_provider(method: str) -> ProviderDefinition:
    try:
        definition = DEFINITIONS[method]
    except (KeyError, TypeError) as exc:
        raise ConfigurationError(f'Unimplemented registered method: {method}') from exc
    if (not isinstance(definition, ProviderDefinition) or definition.method != method
            or not callable(definition.handler)):
        raise ConfigurationError(f'Unimplemented registered method: {method}')
    return definition
