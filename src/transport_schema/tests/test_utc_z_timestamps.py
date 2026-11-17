"""Breaking UTC Z-only serialization: all shared timestamp references must agree."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from backbone_contracts import RobotStateValidator, SchemaRegistry
from backbone_contracts.cli import main

EX = Path(__file__).resolve().parents[1] / 'examples' / 'robot_states'


def example(name: str) -> dict:
    return json.loads((EX / name).read_text(encoding='utf-8'))


CASES = (
    'snapshot', 'localization', 'velocity', 'power_base', 'power_arm', 'faults',
    'manipulator', 'gripper', 'attachment',
)


def doc_and_node(name: str) -> tuple[dict, dict]:
    """Independent examples for each shared timestamp-bearing field."""
    if name in ('manipulator', 'gripper', 'attachment'):
        doc = example('robot_state.tool_gripper.json')
    else:
        doc = example('robot_state.husky_fixed.json')
    if name == 'power_arm':
        doc['power']['sources'].append({
            'power_id':'arm_battery', 'supply_type':'BATTERY', 'status':'OK',
            'observed_at':doc['timestamp']})
    if name in ('localization', 'velocity'):
        node = doc['subsystems']['mobile_base'][name]
    elif name == 'manipulator':
        node = doc['subsystems']['manipulators'][0]
    elif name == 'gripper':
        node = doc['subsystems']['grippers'][0]
    elif name == 'attachment':
        node = doc['attachments'][0]
    elif name.startswith('power_'):
        node = doc['power']['sources'][0 if name == 'power_base' else 1]
    else:
        node = doc if name == 'snapshot' else doc['faults']
    return doc, node


@pytest.mark.parametrize('name', CASES)
@pytest.mark.parametrize('valid', [
    '2026-10-21T10:30:00Z',
    '2026-10-21T10:30:00.125Z',
])
def test_utc_z_valid_for_every_timestamp_ref(name, valid):
    doc, node = doc_and_node(name)
    node['timestamp' if name == 'snapshot' else 'observed_at'] = valid
    assert not SchemaRegistry().validate_errors(doc, 'robot_state.schema.json'), name


@pytest.mark.parametrize('name', CASES)
@pytest.mark.parametrize('invalid', [
    '2026-10-21T10:30:00+00:00',  # UTC instant, wrong contract encoding
    '2026-10-21T12:30:00+02:00',  # convertible but must be normalized
    '2026-10-21T10:30:00',        # no timezone
    '2026-10-21T10:30:00z',       # lowercase z not allowed
    '2026-10-21T25:30:00Z',       # bad time despite Z suffix
    '2026-02-30T10:30:00Z',       # invalid date despite Z suffix
])
def test_utc_z_invalid_for_every_timestamp_ref(name, invalid):
    doc, node = doc_and_node(name)
    node['timestamp' if name == 'snapshot' else 'observed_at'] = invalid
    assert SchemaRegistry().validate_errors(doc, 'robot_state.schema.json'), f'{name}: {invalid}'


def test_schema_definition_exposes_both_format_and_mandatory_suffix():
    shared = SchemaRegistry().schemas['common.schema.json']['$defs']['timestamp']
    assert shared['format'] == 'date-time'
    assert shared['pattern'] == 'Z$'


def test_validator_and_cli_reject_offsets(tmp_path, capsys):
    data = example('robot_state.husky_fixed.json')
    data['timestamp'] = '2026-10-19T14:00:00+02:00'
    report = RobotStateValidator().check(data)
    assert not report.valid
    assert any(f.code == 'SCHEMA.PATTERN' for f in report.findings)
    path = tmp_path / 'offset.json'
    path.write_text(json.dumps(data), encoding='utf-8')
    rc = main(['validate', 'robot_state', str(path)])
    assert rc == 2
    assert 'SCHEMA.PATTERN' in capsys.readouterr().out
