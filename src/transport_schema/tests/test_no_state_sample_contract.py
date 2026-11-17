"""Deleted sampling contract is not part of the public API or evidence vocabulary."""
from __future__ import annotations

import pytest

from backbone_contracts.cli import build_parser
from backbone_contracts.cli_contracts import CONTRACT_HANDLERS
from backbone_contracts.errors import ConfigurationError
from backbone_contracts.resolution.contracts import get_contract
from backbone_contracts.schema_registry import SchemaRegistry
from backbone_contracts.storage.contract_catalog import CONTRACT_TYPES
from backbone_contracts.validation.domain_settings import load_domain_validation_settings


POSE = {
    'frame_id': 'map',
    'position': {'x': 0.0, 'y': 0.0, 'z': 0.0},
    'orientation': {'x': 0.0, 'y': 0.0, 'z': 0.0, 'w': 1.0},
}


def evidence(event_type, **measurements):
    return {
        'schema_version': '1.1',
        'event_id': 'evidence_001',
        'task_id': 'navigation_001',
        'task_revision': 1,
        'execution_id': 'execution_001',
        'robot_id': 'husky_01',
        'event_at': '2026-11-09T12:00:00Z',
        'captured_at': '2026-11-09T12:00:00Z',
        'event_type': event_type,
        **measurements,
    }


def test_document_family_is_fully_unregistered():
    assert 'robot_state_sample' not in CONTRACT_TYPES
    assert 'robot_state_sample' not in CONTRACT_HANDLERS
    with pytest.raises(KeyError):
        SchemaRegistry().validator('robot_state_sample.schema.json')
    with pytest.raises(ConfigurationError):
        get_contract('robot_state_sample')
    with pytest.raises(ConfigurationError):
        load_domain_validation_settings('robot_state_sample')
    with pytest.raises(SystemExit):
        build_parser().parse_args(['validate', 'robot_state_sample', 'sample.json'])


@pytest.mark.parametrize('record', [
    evidence('pose', pose=POSE),
    evidence('motion', motion={'linear_mps': 0.0,
                               'angular_radps': 0.0,
                               'stable_duration_s': 1.5}),
])
def test_direct_pose_or_motion_evidence_still_valid(record):
    assert not SchemaRegistry().validate_errors(record, 'evidence_record.schema.json')


def test_state_reference_evidence_is_no_longer_supported():
    registry = SchemaRegistry()
    record = evidence('state_ref', state_sample_ref='sample_001',
                      state_component='motion')
    assert registry.validate_errors(record, 'evidence_record.schema.json')
    record = evidence('motion', motion={'linear_mps': 0.0,
                                        'angular_radps': 0.0,
                                        'stable_duration_s': 1.5},
                      state_sample_ref='sample_001')
    assert registry.validate_errors(record, 'evidence_record.schema.json')
    assert registry.validate_errors(evidence('pose', pose=POSE, schema_version='1.0'),
                                    'evidence_record.schema.json')
