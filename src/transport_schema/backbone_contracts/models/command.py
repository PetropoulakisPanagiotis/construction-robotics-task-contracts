"""Schema-backed command document; runtime trust remains external."""
from __future__ import annotations

from .schema_contract import SchemaContract


class TaskCommand(SchemaContract):
    schema_name = 'command.schema.json'

    @property
    def task_id(self) -> str:
        return self.require_value('task_id')

    @property
    def task_revision(self) -> int:
        return self.require_value('task_revision')

    @property
    def robot_id(self) -> str:
        return self.require_value('robot_id')
