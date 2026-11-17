"""Offline binding manifest for a composite task execution (not robot control)."""
from __future__ import annotations

from .schema_contract import SchemaContract


class CompositeExecution(SchemaContract):
    schema_name = 'composite_execution.schema.json'

    @property
    def execution_id(self) -> str:
        return self.require_value('execution_id')

    @property
    def task_id(self) -> str:
        return self.require_value('task_id')

    @property
    def bindings(self) -> list[dict]:
        return self.require_value('bindings')

    def check_local(self):
        """Check attempts and temporal order even without a parent task."""
        from ..validation.composite_task_validator import CompositeExecutionValidator
        return CompositeExecutionValidator().check_local(self.to_dict())

    def check_consistency(self, parent, *, started_at=None, evaluated_at=None):
        from ..validation.composite_task_validator import CompositeExecutionValidator
        return CompositeExecutionValidator().check(parent, self.to_dict(),
            started_at=started_at, evaluated_at=evaluated_at)
