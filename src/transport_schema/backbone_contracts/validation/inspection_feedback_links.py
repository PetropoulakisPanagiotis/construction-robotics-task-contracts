"""Check declared inspection-result provenance; feedback never authenticates evidence."""
from __future__ import annotations

from typing import Any, Mapping, Sequence

from ..timestamps import parse_timestamp


def inspection_feedback_problems(task: Mapping[str, Any], events: Sequence[Mapping[str, Any]], *,
                                 capabilities: Mapping[str, Any] | None = None,
                                 max_input_age_s: float | None = None) -> list[str]:
    """Check one execution's capture/result linkage without inferring physical proof."""
    if task.get('task_type') != 'inspection':
        return []
    analysis_requests = {r['request_id']: r for r in task.get('analysis_requests', [])}
    if not analysis_requests:
        return []
    inspection = (capabilities or {}).get('capability_profiles', {}).get('inspection', {})
    sources = {s['source_id']: s for s in inspection.get('data_sources', [])}
    captures: dict[str, Mapping[str, Any]] = {}
    errors = []
    for event in events:
        if event.get('event_type') != 'observation' or event.get('stage') != 'acquiring_data':
            continue
        data = event.get('data', {})
        evidence_id = data.get('evidence_id')
        if evidence_id:
            if evidence_id in captures:
                errors.append(f'Duplicate sensor evidence ID: {evidence_id}')
            captures[evidence_id] = event

    for event in events:
        if event.get('event_type') != 'observation' or event.get('stage') != 'acquiring_data':
            continue
        data = event.get('data', {})
        if 'source_ref' not in data:
            continue
        rid = data.get('request_id')
        request = analysis_requests.get(rid)
        if request is None or request['source_ref'] != data.get('source_ref'):
            errors.append(f'Unexpected analysis request/source: {rid}')
            continue
        source = sources.get(data['source_ref'])
        if capabilities is not None and (source is None or source['source_type'] != 'processing'):
            errors.append(f'Unknown inspection processing source: {data["source_ref"]}')
            continue
        if source is not None:
            allowed = set(source['output_types'])
            if any(output['data_type'] not in allowed for output in data['outputs']):
                errors.append(f'Undeclared output type: {rid}')
        try:
            produced = parse_timestamp(data['produced_at'])
        except (KeyError, ValueError, TypeError):
            errors.append(f'Invalid processing time: {rid}')
            continue
        inputs = []
        for evidence_id in data['input_evidence_refs']:
            record = captures.get(evidence_id)
            if record is None:
                errors.append(f'Missing execution-linked sensor capture {evidence_id} for {rid}')
                continue
            if any(record.get(key) != event.get(key) for key in
                   ('task_id', 'task_revision', 'robot_id', 'execution_id')):
                errors.append(f'Cross-execution sensor input {evidence_id} for {rid}')
                continue
            capture_data = record['data']
            try:
                captured = parse_timestamp(capture_data['observed_at'])
            except (KeyError, ValueError, TypeError):
                errors.append(f'Invalid input capture timestamp {evidence_id}')
                continue
            if captured > produced:
                errors.append(f'Input captured after inference: {evidence_id}')
            if max_input_age_s is not None and (produced - captured).total_seconds() > max_input_age_s:
                errors.append(f'Stale input for inference: {evidence_id}')
            inputs.append(capture_data)
        if source is not None:
            required_sensors = set(source['sensor_refs'])
            actual_sensors = {item.get('sensor_ref') for item in inputs}
            if not required_sensors.issubset(actual_sensors) or not actual_sensors.issubset(required_sensors):
                errors.append(f'Incorrect sensor inputs for {rid}')
            if not set(source['input_types']).issubset({item.get('data_type') for item in inputs}):
                errors.append(f'Missing required input modalities for {rid}')
    return errors
