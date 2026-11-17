"""
Shared strict YAML mapping loader (duplicate mapping keys are forbidden).
"""
from __future__ import annotations

from typing import Any
import yaml
from yaml.nodes import MappingNode

from .errors import ConfigurationError


class NoDuplicateSafeLoader(yaml.SafeLoader):
    """
    Safe YAML loader rejecting duplicate keys, including nested mappings.
    """


def _construct_mapping(loader: NoDuplicateSafeLoader, node: MappingNode, deep: bool = False) -> dict[Any, Any]:
    """
        reject keys already seen
    """

    result: dict[Any, Any] = {}
    for key_node, value_node in node.value:

        key = loader.construct_object(key_node, deep=deep)
        if key in result:
            raise ConfigurationError(f"Duplicate YAML key: {key}")

        result[key] = loader.construct_object(value_node, deep=deep)
    return result


NoDuplicateSafeLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_mapping,
)
