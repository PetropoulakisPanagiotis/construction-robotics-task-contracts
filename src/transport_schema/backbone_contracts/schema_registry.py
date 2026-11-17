"""
Registry for packaged JSON Schema resources.

Loads and manages JSON Schema definitions independently of specific
contract models or validators.

Schemas are organized in nested package directories and may reference
other packaged schemas through relative ``$ref`` URIs. All local schema
resources are preloaded to support reference resolution without remote
fetching.

Public ``schema_name`` arguments use logical filenames
(e.g. ``robot_state.schema.json``), independently of the physical
directory structure.

The registry provides schema access and reference resolution only.
Structural validation and contract-specific semantic checks are
handled by their respective validators.
"""
from __future__ import annotations

import json
from importlib import resources
from pathlib import Path
from typing import Any, Mapping

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource


def _schema_files(folder: Any, prefix: str = ""):
    """
    Find all schemas JSON at a folder
    """
    for item in sorted(folder.iterdir(), key=lambda p: p.name):
        relative = f"{prefix}{item.name}"
        if item.is_dir():
            yield from _schema_files(item, relative + "/")
        elif item.is_file() and item.name.endswith(".schema.json"):
            yield relative, item


class SchemaRegistry:
    def __init__(self, schema_dir: str | Path | None = None):
        if schema_dir is None:
            root = resources.files("schema")
        else:
            root = Path(schema_dir)
            if not root.is_dir():
                raise NotADirectoryError(root)

        items = list(_schema_files(root))
        if not items:
            raise FileNotFoundError("No local JSON Schemas found")

        self.schemas: dict[str, dict[str, Any]] = {}
        registry = Registry() # Find that can be referenced via $ref

        for relative_path, path in items:
            schema = json.loads(path.read_text(encoding="utf-8"))
            Draft202012Validator.check_schema(schema)

            name = Path(relative_path).name
            if name in self.schemas: # Filenames
                raise ValueError(f"Duplicate schema name: {name}")

            if schema.get("$id") != relative_path:
                raise ValueError(f"Schema $id must equal packaged relative path: {relative_path}")

            self.schemas[name] = schema

            # Fill out registry #
            resource = Resource.from_contents(schema)
            registry = registry.with_resource(relative_path, resource)

        self._registry = registry
        self._format_checker = FormatChecker() # For supported format rules

    def validator(self, name: str) -> Draft202012Validator:
        """
            Get Draft202012Validator of a schema
        """
        try:
            schema = self.schemas[name]
        except KeyError as exc:
            raise KeyError(f"Schema unavailable: {name}") from exc

        return Draft202012Validator(schema, registry=self._registry,
                                    format_checker=self._format_checker)

    def validate_errors(self, data: Mapping[str, Any],
                        schema_name: str) -> list[Any]:
        """
            data     -> json instance
            No erros -> empty list
        """
        return sorted(self.validator(schema_name).iter_errors(data),
                      key=lambda e: tuple(str(x) for x in e.absolute_path))
