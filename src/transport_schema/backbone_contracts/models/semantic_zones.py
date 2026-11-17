"""Semantic topology and zones; map selection remains a separate resolution step."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from ..resolution.providers.environment import resolve_zone_resources
from ..validation.result import ValidationReport
from ..validation.semantic_environment_validator import SemanticEnvironmentValidator
from ..validation.local_checks import check_semantic_local
from ..validation.result import ValidationReport
from .schema_contract import SchemaContract


class SemanticZones(SchemaContract):
    schema_name = 'semantic_zones.schema.json'

    @property
    def revision(self) -> int:
        return self.require_value('revision')

    @property
    def validated(self) -> bool:
        """A document declaration; not a runtime admission decision."""
        return self.require_value('validated')

    @property
    def topology(self) -> dict[str, Any]:
        return self.require_value('topology')

    @property
    def zones(self) -> dict[str, Any]:
        return self.require_value('zones')

    def zone(self, zone_ref: str) -> dict[str, Any]:
        return self.zones[zone_ref]

    def candidates(self, zone_ref: str, resources: Mapping[str, Mapping[str, Any]],
                   registrations: Mapping[str, Mapping[str, Any]] | None = None) -> dict[str, Any]:
        """Propose same-frame resource candidates, not registered navigation maps."""
        return resolve_zone_resources(zone_ref, self.to_dict(),
                                      {key: dict(value) for key, value in resources.items()},
                                      {key: dict(value) for key, value in (registrations or {}).items()})

    def check_consistency(self, resources: Mapping[str, Mapping[str, Any]], *,
                          root: Path | None = None,
                          registrations: Mapping[str, Mapping[str, Any]] | None = None) -> ValidationReport:
        return SemanticEnvironmentValidator().check(self.to_dict(), resources, root=root,
                                                    registrations=registrations)

    def check_local(self) -> ValidationReport:
        """Validate local domain invariants beyond JSON Schema structure."""
        return check_semantic_local(self.to_dict())
