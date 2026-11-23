"""Schema-backed feedback document; runtime trust remains external."""
from __future__ import annotations

from .schema_contract import SchemaContract


class TaskFeedback(SchemaContract):
    schema_name = 'feedback.schema.json'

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
    def execution_id(self) -> str:
        return self.require_value('execution_id')

    @property
    def event_id(self) -> str:
        return self.require_value('event_id')

    @property
    def event_type(self) -> str:
        return self.require_value('event_type')

    @property
    def command_id(self) -> str | None:
        """Command identity only on command acknowledgment feedback."""
        if self.event_type != 'command_ack':
            return None
        return self.get_value('data.command_id')

    def check_local(self):
        """Validate the timestamp chain within a single feedback envelope."""
        from ..timestamps import parse_timestamp
        from ..types.enums import Severity
        from ..validation.result import ValidationReport
        report = ValidationReport()
        event = self.to_dict()
        try:
            stamp = parse_timestamp(event['event_at'])
            data = event.get('data', {})
            candidates = [data.get('observed_at'), data.get('produced_at'),
                          data.get('goal_error', {}).get('observed_at')]
            for value in candidates:
                if value is not None and parse_timestamp(value) > stamp:
                    report.add('local', Severity.ERROR.value, 'FEEDBACK.FUTURE_OBSERVATION',
                               'Observation timestamp follows feedback event timestamp', blocking=True)
        except (KeyError, TypeError, ValueError):
            report.add('local', Severity.ERROR.value, 'FEEDBACK.TIMESTAMP',
                       'Invalid feedback timestamp', blocking=True)
        return report
