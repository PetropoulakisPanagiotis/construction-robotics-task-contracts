"""Small schema-bound contract extension of the existing transactional model."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from ..base import ContractModel, ContractValidator, set_path, delete_path
from ..errors import ContractValidationError
from ..storage.json_store import JsonStore
from ..validation.result import ValidationReport
from ..validation.schema_validator import SchemaValidator


class SchemaBindingValidator:
    """Expose SchemaValidator through the ContractModel validator protocol."""

    def __init__(self, schema_name: str, schemas: SchemaValidator | None = None):
        self.schema_name = schema_name
        self.schemas = schemas or SchemaValidator()

    def check(self, document: Mapping[str, Any], *, context: Any = None) -> ValidationReport:
        return self.schemas.check(document, self.schema_name)


class SchemaContract(ContractModel):
    schema_name: str | None = None

    def __init__(self, data: Mapping[str, Any], *, validator: ContractValidator | None = None,
                 validate: bool = True, source_path: str | Path | None = None,
                 context: Any = None):
        if self.schema_name is None:
            raise TypeError('Concrete contract must identify a schema_name')
        super().__init__(data, validator=validator or SchemaBindingValidator(self.schema_name),
                         validate=validate, source_path=source_path, context=context)

    def _assert_local_candidate(self, candidate: Mapping[str, Any]) -> None:
        """Block invalid local geometry/references on all Python write paths."""
        if not hasattr(self, 'check_local'):
            return
        structure = SchemaBindingValidator(self.schema_name).check(candidate)
        if not structure.valid:
            raise ContractValidationError(structure)
        local = type(self)(candidate, validate=False).check_local()
        if not local.valid:
            raise ContractValidationError(local)

    def update(self, changes: Mapping[str, Any], *, context: Any = None,
               create: bool = True) -> None:
        candidate = self.to_dict()
        for field, value in changes.items():
            set_path(candidate, field, value, create=create)
        self._assert_local_candidate(candidate)
        super().update(changes, context=context, create=create)

    def delete_value(self, path: str) -> None:
        candidate = self.to_dict()
        delete_path(candidate, path)
        self._assert_local_candidate(candidate)
        super().delete_value(path)

    @classmethod
    def load(cls, path: str | Path, *, validator: ContractValidator | None = None,
             context: Any = None) -> 'SchemaContract':
        """Read and structurally validate an offline contract document."""
        effective = validator or SchemaBindingValidator(cls.schema_name)
        document = JsonStore(effective).read(path, context=context)
        return cls(document, validator=effective, validate=False,
                   source_path=path, context=context)

    def save(self, path: str | Path | None = None, *, overwrite: bool = False,
             context: Any = None) -> Path:
        """Persist an offline edit; never modify a registered historical revision."""
        target = Path(path) if path is not None else self.source_path
        if target is None:
            raise ValueError('Target path required for a new document')
        self._assert_local_candidate(self._data)
        effective = self._effective_context(context)
        result = JsonStore(self._validator).save(target, self._data,
                                                 overwrite=overwrite, context=effective)
        self._bind_after_success(context)
        self.source_path = result
        return result
