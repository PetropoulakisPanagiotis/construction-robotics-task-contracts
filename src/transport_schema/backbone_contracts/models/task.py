"""Schema-backed task document; runtime trust remains external."""
from __future__ import annotations

from .schema_contract import SchemaContract


class Task(SchemaContract):
    schema_name = 'task.schema.json'

    @property
    def task_id(self) -> str:
        return self.require_value('task_id')

    @property
    def task_revision(self) -> int:
        return self.require_value('task_revision')

    @property
    def robot_id(self) -> str:
        return self.require_value('robot_id')

    @property
    def task_type(self) -> str:
        return self.require_value('task_type')

    @property
    def targets(self) -> list[dict]:
        """Optional IFC construction targets, distinct from payload and navigation goals."""
        return self.get_value('targets', [])

    @property
    def lifting(self) -> dict | None:
        """Optional lifting intent; motion planning remains robot-local."""
        return self.get_value('lifting')

    @property
    def verification_policy_ref(self) -> dict | None:
        return self.get_value('verification_policy_ref')

    @property
    def is_composite(self) -> bool:
        return self.task_type == 'composite'

    @property
    def steps(self) -> list[dict]:
        return self.get_value('steps') if self.is_composite else []

    def check_local(self):
        """Validate composite graph locally; child identities require resolution."""
        from ..validation.result import ValidationReport
        if not self.is_composite:
            return ValidationReport()
        from ..validation.composite_task_validator import CompositeTaskValidator
        return CompositeTaskValidator().check(self.to_dict(), require_children=False)

    def check_consistency(self, children):
        from ..validation.composite_task_validator import CompositeTaskValidator
        return CompositeTaskValidator().check(self.to_dict(), children=children)
