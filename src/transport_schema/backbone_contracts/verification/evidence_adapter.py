"""Adapt registered EvidenceRecord events to check observations using explicit bindings.

Bindings and trusted IDs must be supplied by an authenticated ingestion layer.
An event ID, feedback report, or imported JSON never establishes source trust.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Mapping, Sequence

from ..timestamps import parse_timestamp
from ..validation.schema_validator import SchemaValidator


class EvidenceRecordAdapter:
    """Project supported measurements without inferring providers or outcomes."""

    def __init__(self):
        self.schemas = SchemaValidator()

    def adapt(self, records: Sequence[Mapping[str, Any]],
              bindings: Sequence[Mapping[str, Any]], *,
              task: Mapping[str, Any], execution_id: str,
              started_at: str, evaluated_at: str) -> tuple[list[dict[str, Any]], list[str]]:
        """Each binding names event_id, phase, checkpoint, check_id, provider_id, method.

        The caller must authenticate the whole event and its binding before
        including the event ID in trusted_evidence_ids. No default provider is
        chosen from the capability registry.
        """
        start, now = parse_timestamp(started_at), parse_timestamp(evaluated_at)
        counts = Counter(r.get('event_id') for r in records if isinstance(r, Mapping))
        bound = Counter(b.get('event_id') for b in bindings if isinstance(b, Mapping))
        by_id = {r['event_id']: r for r in records if isinstance(r, Mapping) and
                 isinstance(r.get('event_id'), str)}
        observations = []
        problems = []
        for binding in bindings:
            if not isinstance(binding, Mapping):
                problems.append('Malformed evidence binding')
                continue
            identity = binding.get('event_id')
            if (not isinstance(identity, str) or counts[identity] != 1 or bound[identity] != 1):
                problems.append('Missing or duplicate bound EvidenceRecord: ' + str(identity))
                continue
            record = by_id[identity]
            report = self.schemas.check(record, 'evidence_record.schema.json')
            if not report.valid:
                problems.append('Invalid EvidenceRecord: ' + identity)
                continue
            if any(record.get(k) != v for k, v in (
                    ('task_id', task['task_id']), ('task_revision', task['task_revision']),
                    ('execution_id', execution_id), ('robot_id', task['robot_id']))):
                problems.append('EvidenceRecord execution identity mismatch: ' + identity)
                continue
            try:
                captured = parse_timestamp(record['captured_at'])
                emitted = parse_timestamp(record['event_at'])
                if not start <= captured <= emitted <= now:
                    raise ValueError('outside execution interval')
            except (TypeError, ValueError, KeyError, OverflowError):
                problems.append('EvidenceRecord time mismatch: ' + identity)
                continue
            required = ('phase', 'checkpoint', 'check_id', 'provider_id', 'method')
            if any(not isinstance(binding.get(k), str) or not binding[k].strip()
                   for k in required):
                problems.append('Incomplete evidence binding: ' + identity)
                continue
            check = binding['check_id']
            kind = record['event_type']
            if kind == 'pose' and check in ('goal_position', 'goal_orientation'):
                value = record['pose']['position' if check == 'goal_position' else 'orientation']
                frame = record['pose']['frame_id']
            elif kind == 'motion' and check == 'robot_stopped':
                motion = record['motion']
                value = {'linear_speed_mps': motion['linear_mps'],
                         'angular_speed_radps': motion['angular_radps'],
                         'stable_duration_s': motion['stable_duration_s']}
                frame = None
            elif kind in ('sensor_record', 'acquisition_interval') and check == 'requested_data_present':
                requests = task.get('acquisition', {}).get('sensor_requests', [])
                request = next((r for r in requests if
                                binding['checkpoint'] == 'inspection:' + r['request_id']), None)
                if (task['task_type'] != 'inspection' or request is None or
                        record['sensor_ref'] != request['sensor_ref'] or
                        record['data_type'] != request['data_type'] or
                        (kind == 'acquisition_interval' and
                         record['request_id'] != request['request_id'])):
                    problems.append('Sensor evidence does not match inspection request: ' + identity)
                    continue
                if kind == 'acquisition_interval' and request.get('duration_s') is not None:
                    duration = (parse_timestamp(record['capture_ended_at']) -
                                parse_timestamp(record['capture_started_at'])).total_seconds()
                    if duration < request['duration_s'] or duration < 0:
                        problems.append('Insufficient acquisition interval: ' + identity)
                        continue
                value = True  # Data reference exists; integrity/authenticity remains external.
                frame = None
            elif kind == 'delivery_receipt' and check in ('payload_at_destination', 'destination_handover'):
                unit = binding['checkpoint'].removeprefix('delivery:')
                if (record['stage'] != 'unloading' or
                        not binding['checkpoint'].startswith('delivery:') or
                        unit not in record['load_unit_ids']):
                    problems.append('Receipt load unit mismatch: ' + identity)
                    continue
                value = {'payload_id': record['payload_id'],
                         'destination_ref': record['destination_zone_ref'],
                         'verified_at_destination': True}
                frame = None
            else:
                problems.append('Unsupported EvidenceRecord/check mapping: ' + identity)
                continue
            observation = {'evidence_id': identity, 'task_id': record['task_id'],
                           'task_revision': record['task_revision'],
                           'execution_id': execution_id, 'robot_id': record['robot_id'],
                           'observed_at': record['captured_at'], 'phase': binding['phase'],
                           'checkpoint': binding['checkpoint'], 'check_id': check,
                           'provider_id': binding['provider_id'], 'method': binding['method'],
                           'observed': value}
            if frame is not None:
                observation['frame_id'] = frame
            if kind == 'delivery_receipt':
                observation['actor_id'] = record['actor_id']
            observations.append(observation)
        return observations, problems
