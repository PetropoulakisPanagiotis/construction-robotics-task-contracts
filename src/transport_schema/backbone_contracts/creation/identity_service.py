"""
Allocate identities explicitly for genuinely new information objects only.

This reserves an identifier in the selected local registry; it does not create
or validate a task/command/execution entity, or ensure idempotency of a logical
creation request. Callers must persist and reuse the returned ID on retries.
"""
from __future__ import annotations

from pathlib import Path
from typing import Literal, overload

from ..types.enums import EntityKind
from ..types.identifiers import TaskId, CommandId, ExecutionId

from ..storage.identity_registry import IdentifierAllocator


# IDENTITY SERVICE: reserve new IDs without modifying resolution documents. #
# The allocator owns runtime checks and local registry persistence.         #
class IdentityService:
    """
    Explicit, local create-only identity service, independent of resolution.
    """

    # Bind ID allocation to the caller-selected local registry root. #
    def __init__(self, registry_root: Path | str):
        self.allocator = IdentifierAllocator(registry_root)

    # NEW ID: each call reserves a fresh UUID4; retries must reuse prior IDs. #
    @overload
    def allocate_new(self, kind: Literal[EntityKind.TASK, 'task']) -> TaskId: ...

    @overload
    def allocate_new(self, kind: Literal[EntityKind.COMMAND, 'command']) -> CommandId: ...

    @overload
    def allocate_new(self, kind: Literal[EntityKind.EXECUTION, 'execution']) -> ExecutionId: ...

    @overload
    def allocate_new(self, kind: EntityKind | str) -> TaskId | CommandId | ExecutionId: ...

    def allocate_new(self, kind: EntityKind | str) -> TaskId | CommandId | ExecutionId:
        """
            Reserve one UUID4 ID for a genuinely new entity.

            `kind` is also validated at runtime by IdentifierAllocator, not only by
            the Literal hint. Repeated calls create *different* identities; logical
            idempotency belongs to the future transactional entity repository.
        """
        selected = EntityKind(kind)
        value = self.allocator.create(selected.value)
        identifier_type = {
            EntityKind.TASK: TaskId,
            EntityKind.COMMAND: CommandId,
            EntityKind.EXECUTION: ExecutionId,
        }[selected]
        return identifier_type(value)
