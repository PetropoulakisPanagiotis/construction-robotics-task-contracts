"""Static child references and runtime execution bindings for composite tasks.

The task definition is immutable. Bindings identify attempts, not successes;
only an independent accepted child outcome can establish task completion.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Mapping, Sequence

from ..timestamps import parse_timestamp
from ..types.enums import Severity
from .result import ValidationReport
from .schema_validator import SchemaValidator


def child_index(children: Sequence[Mapping[str, Any]]) -> dict[tuple[str, int], Mapping[str, Any]]:
    """Index exact task revisions; conflicting duplicates are never selected."""
    result: dict[tuple[str, int], Mapping[str, Any]] = {}
    for child in children:
        key = (child.get('task_id'), child.get('task_revision'))
        if key in result:
            raise ValueError(f'Duplicate child task revision: {key!r}')
        result[key] = child
    return result


class CompositeTaskValidator:
    """Check dependency graph and immutable child references, without admission."""

    def __init__(self, schemas: SchemaValidator | None = None):
        self.schemas = schemas or SchemaValidator()

    def check(self, task: Mapping[str, Any], *, children: Sequence[Mapping[str, Any]] | None = None,
              ancestors: frozenset[tuple[str, int]] = frozenset(),
              require_children: bool = True) -> ValidationReport:
        report = self.schemas.check(task, 'task.schema.json')
        if not report.valid or task.get('task_type') != 'composite':
            return report

        def issue(code: str, message: str, *, unknown: bool = False) -> None:
            report.add('consistency', Severity.UNKNOWN.value if unknown else Severity.ERROR.value,
                       code, message, blocking=not unknown)

        identity = (task['task_id'], task['task_revision'])
        if len(ancestors) >= 32:
            issue('TASK.COMPOSITE_DEPTH', 'Composite nesting depth exceeds the supported limit')
            return report
        if identity in ancestors:
            issue('TASK.COMPOSITE_CYCLE', f'Recursive task reference: {identity!r}')
            return report
        names = [step['step_id'] for step in task['steps']]
        if len(names) != len(set(names)):
            issue('TASK.STEP_DUPLICATE', 'Duplicate step_id within composite task')
        edges = {s['step_id']: set(s['depends_on']) for s in task['steps']}
        for step in task['steps']:
            name = step['step_id']
            for dependency in step['depends_on']:
                if dependency not in edges:
                    issue('TASK.DEPENDENCY_UNKNOWN', f'{name}: unknown prerequisite {dependency}')
                if dependency == name:
                    issue('TASK.DEPENDENCY_SELF', f'{name}: self dependency')
            ref = (step['task_ref']['task_id'], step['task_ref']['task_revision'])
            if ref == identity or ref in ancestors:
                issue('TASK.COMPOSITE_CYCLE', f'{name}: recursive ancestor task reference')
        explored: set[str] = set()
        visiting: set[str] = set()

        def visit(name: str) -> None:
            if name in visiting:
                issue('TASK.DEPENDENCY_CYCLE', f'Dependency cycle at {name}')
                return
            if name in explored:
                return
            visiting.add(name)
            for dep in edges[name]:
                if dep in edges:
                    visit(dep)
            visiting.remove(name)
            explored.add(name)

        for name in edges:
            visit(name)
        if children is None:
            if require_children:
                issue('TASK.CHILDREN_UNRESOLVED', 'Exact child task documents not supplied', unknown=True)
            return report
        try:
            indexed = child_index(children)
        except ValueError as exc:
            issue('TASK.CHILD_DUPLICATE', str(exc))
            return report
        for step in task['steps']:
            ref = step['task_ref']
            key = (ref['task_id'], ref['task_revision'])
            child = indexed.get(key)
            if child is None:
                issue('TASK.CHILD_MISSING', f"{step['step_id']}: exact task {key!r} unavailable", unknown=True)
                continue
            structure = self.schemas.check(child, 'task.schema.json')
            report.extend(structure)
            if not structure.valid:
                continue
            if child['robot_id'] != task['robot_id']:
                issue('TASK.CHILD_ROBOT', f"{step['step_id']}: assigned robot mismatch")
            if child.get('issue_policy_set_id') != task['issue_policy_set_id']:
                # Different policies may be legitimate if explicitly reviewed; not silently inherited.
                issue('TASK.CHILD_POLICY_REVIEW',
                      f"{step['step_id']}: child has separate issue policy", unknown=True)
            if child['task_type'] == 'composite':
                report.extend(self.check(child, children=children, ancestors=ancestors | {identity}))
        return report


class CompositeExecutionValidator:
    """Validate binding identities/attempts locally, then parent references."""

    def __init__(self, schemas: SchemaValidator | None = None):
        self.schemas = schemas or SchemaValidator()

    def check_local(self, binding: Mapping[str, Any]) -> ValidationReport:
        """Reject reused execution IDs and malformed attempt sequences on save."""
        report = self.schemas.check(binding, 'composite_execution.schema.json')
        if not report.valid:
            return report

        def error(code: str, message: str) -> None:
            report.add('consistency', 'ERROR', code, message, blocking=True)

        executions = {binding['execution_id']}
        attempts: dict[str, set[int]] = defaultdict(set)
        timestamps: dict[str, list[tuple[int, Any]]] = defaultdict(list)
        for entry in binding['bindings']:
            name = entry['step_id']
            eid = entry['execution_id']
            if eid in executions:
                error('EXEC.EXECUTION_REUSE', f'Reused execution_id {eid}')
            executions.add(eid)
            if entry['attempt'] in attempts[name]:
                error('EXEC.ATTEMPT_DUPLICATE', f'{name}: repeated attempt number')
            attempts[name].add(entry['attempt'])
            try:
                timestamps[name].append((entry['attempt'], parse_timestamp(entry['bound_at'])))
            except (TypeError, ValueError):
                error('EXEC.INVALID_TIME', f'{name}: invalid binding timestamp')
        for name, series in timestamps.items():
            ordered = sorted(series)
            if [number for number, _ in ordered] != list(range(1, len(ordered) + 1)):
                error('EXEC.ATTEMPT_SEQUENCE', f'{name}: attempts must start at 1 and be consecutive')
            if any(t1 >= t2 for (_, t1), (_, t2) in zip(ordered, ordered[1:])):
                error('EXEC.ATTEMPT_TIME', f'{name}: attempt timestamps not increasing')
        return report

    def check(self, task: Mapping[str, Any], binding: Mapping[str, Any], *,
              started_at: str | None = None, evaluated_at: str | None = None) -> ValidationReport:
        report = CompositeTaskValidator(self.schemas).check(task, require_children=False)
        report.extend(self.check_local(binding))
        if not report.valid:
            return report
        if task['task_type'] != 'composite':
            report.add('consistency', 'ERROR', 'EXEC.NOT_COMPOSITE',
                       'Parent is not composite', blocking=True)
            return report

        def error(code: str, message: str) -> None:
            report.add('consistency', 'ERROR', code, message, blocking=True)

        for key in ('task_id', 'task_revision', 'robot_id'):
            if binding[key] != task[key]:
                error('EXEC.PARENT_IDENTITY', f'Parent {key} mismatch')
        known = {step['step_id']: step['task_ref'] for step in task['steps']}
        start = parse_timestamp(started_at) if started_at is not None else None
        now = parse_timestamp(evaluated_at) if evaluated_at is not None else None
        if start is not None and now is not None and start > now:
            error('EXEC.TIME_INTERVAL', 'Parent start later than evaluation')
        for entry in binding['bindings']:
            name = entry['step_id']
            ref = known.get(name)
            if ref is None:
                error('EXEC.STEP_UNKNOWN', f'Unknown bound step {name}')
            elif any(entry[key] != ref[key] for key in ('task_id', 'task_revision')):
                error('EXEC.CHILD_REVISION', f'{name}: bound child task revision mismatch')
            when = parse_timestamp(entry['bound_at'])
            if start is not None and when < start:
                error('EXEC.TIME_BEFORE_START', f'{name}: bound before parent execution')
            if now is not None and when > now:
                error('EXEC.TIME_IN_FUTURE', f'{name}: binding after evaluation')
        return report
