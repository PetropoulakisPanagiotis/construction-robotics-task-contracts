"""Declarative power-source references; no live electrical or admission assessment."""
from __future__ import annotations

from typing import Any, Mapping, Sequence


def power_connection_issues(source_ids: Sequence[str], consumers: set[str],
                            connections: Sequence[Mapping[str, Any]], *,
                            source_path: str, connections_path: str) -> list[tuple[str, str, str]]:
    """Check identities across schema-valid inventory and supply declarations."""
    issues = []
    if len(source_ids) != len(set(source_ids)):
        issues.append(('POWER.DUPLICATE_SOURCE', 'Duplicate power source ID', source_path))

    sources = set(source_ids)
    seen = set()
    for index, connection in enumerate(connections):
        consumer = connection['consumer_ref']['id']
        path = f'{connections_path}.{index}'
        if consumer in seen:
            issues.append(('POWER.DUPLICATE_CONSUMER',
                           f'Multiple supply declarations for subsystem {consumer}',
                           f'{path}.consumer_ref.id'))
        seen.add(consumer)
        if consumer not in consumers:
            issues.append(('POWER.UNKNOWN_CONSUMER',
                           f'Undeclared power consumer subsystem {consumer}',
                           f'{path}.consumer_ref.id'))
        for source_index, source_id in enumerate(connection['power_source_ids']):
            if source_id not in sources:
                issues.append(('POWER.UNKNOWN_SOURCE',
                               f'Undeclared power source {source_id}',
                               f'{path}.power_source_ids.{source_index}'))
    return issues
