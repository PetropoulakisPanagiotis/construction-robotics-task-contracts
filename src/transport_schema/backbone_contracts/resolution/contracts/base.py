"""
Bind a document family to the shared, offline information resolver.

Bindings select a schema and vetted rule modules, document producer-owned
inputs, and reference an *existing* validator. The approved rule modules
determine resolvable targets and MARK_UNKNOWN permissions; no duplicated lists
are maintained in Python or the contract YAML. They never implement schema/semantic
validation, produce physical observations, or grant robot execution permission.

Only explicitly registered bindings can be executed by ResolutionEngine.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Protocol

from ...errors import ConfigurationError
from ...base import ContractValidator
from ...schema_registry import SchemaRegistry
from ...validation.result import ValidationReport
from ..source_types import SourceDiagnostic
from .manifest import load_packaged_manifest, packaged_rule_permissions


class ValidatorFactory(Protocol):
    def __call__(self, *, schemas: SchemaRegistry) -> ContractValidator:
        ...

class ContextSession:
    """
    Per-``resolve()`` working state, shared by all rules for that candidate.

    ``context`` contains additional validation inputs (e.g. StateContext with an
    exact registered profile); ``report`` records contract-specific reference-loading findings. A fresh session is created for each resolve call.
    """

    def __init__(self, context: Any = None):
        self.context = context
        self.report = ValidationReport()

    def ensure(self, candidate: dict[str, Any]) -> None:
        """
        Optionally update contextual references as candidate fields are resolved.

        The base implementation has nothing to load. A document-specific session
        may override this hook (e.g. to load the exact robot profile revision).
        """


@dataclass(frozen=True)
class ResolutionContract:
    """
    Declare *how* a registered document family uses the shared resolver.

    The packaged YAML manifest selects reviewed rule modules and assigns producer
    responsibility. Resolvable paths and MARK_UNKNOWN targets are derived from
    the approved rule files; validators and context logic remain in Python.
    Final validation uses the validator reference, not code duplicated here.
    """

    document_type: str                    # E.g. 'robot_state'; exact registered contract family.
    schema_name: str                      # Canonical JSON Schema filename for final validation.
    rule_modules: tuple[str, ...]         # Ordered YAML rule modules for this family.
    validator_factory: ValidatorFactory   # Existing validator using the selected schema registry.

    # Each registration owns its source/default restrictions, independently. #
    sources_schema_name: str = field(kw_only=True)
    defaults_schema_name: str = field(kw_only=True)
    permits_sources: bool = field(default=True, kw_only=True)

    # Reviewed ownership for schema-required or conditionally required inputs   #
    # (e.g. observed pose from localization). These comments do NOT supply data #
    # or make optional fields mandatory. Missing/stale coverage causes errors;  #
    # conflicting value-generation rules can generate warnings.                 #
    reviewed_inputs: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        manifest = load_packaged_manifest(self.document_type, self.schema_name)
        if self.rule_modules != manifest.rule_modules:
            raise ConfigurationError('Rule modules differ from the registered contract manifest')

    @property
    def allowed_paths(self) -> frozenset[str]:
        """
        Targets declared in the reviewed, packaged YAML rule modules.

        Runtime-injected rules cannot extend this set. A schema-backed field
        with no rule simply has no resolution behavior.
        """
        return packaged_rule_permissions(self.document_type, self.schema_name).allowed_paths # all approved YAML rule targets

    @property
    def unknown_status_paths(self) -> frozenset[str]:
        """
        Targets of MARK_UNKNOWN in reviewed, packaged YAML rule modules.

        The rule loader also checks the schema and configured policy; these
        permissions are never inferred from a caller-injected YAML file.
        """
        return packaged_rule_permissions(self.document_type, self.schema_name).unknown_status_paths


    def prepare_context(self, context: Any, validator: ContractValidator) -> Any:
        """Select contract-specific effective defaults before creating a session."""
        return context

    def source_target_issues(self, source_id: str, definition: Mapping[str, Any]) -> tuple[SourceDiagnostic, ...]:
        """Additional contract restrictions; providers own method-specific checks."""
        return ()

    def context_session(self, context: Any, registry_root: Any) -> ContextSession:
        """
        Create one session per resolve call; base binding needs no registry.
        """
        return ContextSession(context)

    # E.g. robot without a manipulator #
    def skip_rule(self, path: str, candidate: dict[str, Any], context: Any) -> bool:
        """
        Whether a rule is irrelevant for this candidate/context (default: no).

        Specialized bindings may skip missing subsystem rules for capabilities
        absent from the exact registered profile; this does not bypass validation.
        """
        return False
