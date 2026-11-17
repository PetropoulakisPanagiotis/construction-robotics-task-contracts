"""Regression checks for approved mathematical functions and field bindings."""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

import pytest
import yaml

from backbone_contracts import RobotStateValidator, StateContext
from backbone_contracts.errors import ConfigurationError
from backbone_contracts.validation.checks import CheckRegistry, CheckRunner
from backbone_contracts.validation.robot_state_checks import load_robot_state_check_bindings
from backbone_contracts.validation.checks.geometry import (check_quaternion_unit_norm,
                                                           check_rotation_matrix_so3)
from backbone_contracts.validation.result import ValidationReport

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / 'examples' / 'robot_states' / 'robot_state.husky_fixed.json'
CHECK_CONFIG = ROOT / 'validation_config' / 'checks' / 'robot_state.yaml'


def husky():
    return json.loads(EXAMPLE.read_text(encoding='utf-8'))


def codes(document, context=None):
    return {f.code for f in RobotStateValidator().check(document, context=context).findings}


def test_registry_lists_only_reviewed_functions():
    registry = CheckRegistry()
    assert {entry.check_id for entry in registry.list_checks()} == {
        'QUATERNION_UNIT_NORM', 'ROTATION_MATRIX_SO3', 'STOPPED_VELOCITY_CONSISTENCY',
    }
    with pytest.raises(ConfigurationError, match='Unregistered mathematical check'):
        registry.get('os.system')


def test_packaged_bindings_are_active_and_preserve_report_codes():
    bindings = load_robot_state_check_bindings()
    assert [b.binding_id for b in bindings] == ['localization_quaternion', 'stopped_base_velocity']

    document = husky()
    assert RobotStateValidator().check(document).valid
    document['subsystems']['mobile_base']['localization']['pose']['orientation'] = {
        'x': 0, 'y': 0, 'z': 0, 'w': 0.8,
    }
    assert 'STATE.QUATERNION_NORM' in codes(document)
    assert not RobotStateValidator().check(document).valid


def test_quaternion_boundary_preserved_and_absent_pose_skipped():
    document = husky()
    q = document['subsystems']['mobile_base']['localization']['pose']['orientation']
    q.update(x=0, y=0, z=0, w=0.9995)
    assert 'STATE.QUATERNION_NORM' not in codes(document)
    q['w'] = 0.998
    assert 'STATE.QUATERNION_NORM' in codes(document)

    location = document['subsystems']['mobile_base']['localization']
    location['status'] = 'LOST'
    location.pop('pose')
    assert 'STATE.QUATERNION_NORM' not in codes(document)


def test_stopped_consistency_uses_context_not_duplicate_yaml_limits():
    document = husky()
    base = document['subsystems']['mobile_base']
    base['motion_state'] = 'STOPPED'
    base['velocity']['status'] = 'KNOWN'
    base['velocity']['linear_x_mps'] = 0.02
    base['velocity']['angular_z_radps'] = 0

    assert 'STATE.STOPPED_VELOCITY_MISMATCH' not in codes(document)
    assert 'STATE.STOPPED_VELOCITY_MISMATCH' in codes(
        document, StateContext(stopped_linear_tolerance_mps=0.01))

    base['velocity'] = {'status': 'UNKNOWN'}
    report = RobotStateValidator().check(document)
    findings = [f for f in report.findings if f.code == 'STATE.STOPPED_UNVERIFIED']
    assert len(findings) == 1
    assert findings[0].severity == 'UNKNOWN' and not findings[0].blocking
    assert report.valid and report.decision == 'REVIEW_REQUIRED'


def test_so3_registered_but_not_applied_to_current_robot_state():
    assert check_rotation_matrix_so3([[1, 0, 0], [0, 1, 0], [0, 0, 1]], tolerance=1e-6).status == 'PASS'
    assert check_rotation_matrix_so3([[0, -1, 0], [1, 0, 0], [0, 0, 1]], tolerance=1e-6).status == 'PASS'
    assert check_rotation_matrix_so3([[-1, 0, 0], [0, 1, 0], [0, 0, 1]], tolerance=1e-6).status == 'FAIL'
    assert check_rotation_matrix_so3([[1, 1, 0], [0, 1, 0], [0, 0, 1]], tolerance=1e-6).status == 'FAIL'
    assert check_rotation_matrix_so3([[1, 0], [0, 1]], tolerance=1e-6).status == 'FAIL'
    assert check_rotation_matrix_so3([[float('nan'), 0, 0], [0, 1, 0], [0, 0, 1]],
                                     tolerance=1e-6).status == 'FAIL'
    assert check_quaternion_unit_norm({'x': 0, 'y': 0, 'z': 0, 'w': float('nan')},
                                      tolerance=1e-3).status == 'FAIL'

    # An additional, explicitly configured binding is executed via the same runner. #
    document = husky()
    document['example_rotation'] = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    bindings = list(load_robot_state_check_bindings())
    from backbone_contracts.validation.checks.config import CheckBinding
    bindings.append(CheckBinding('example_matrix', 'ROTATION_MATRIX_SO3', 'example_rotation',
                                 'subsystems.mobile_base.motion_state', ('STOPPED',), {'tolerance': 1e-6}))
    runner = CheckRunner(tuple(bindings))
    report = ValidationReport()
    runner.run_extensions(document, context=StateContext(), report=report)
    assert not report.findings
    document['subsystems']['mobile_base']['motion_state'] = 'STOPPED'
    document['example_rotation'][0][0] = -1
    runner.run_extensions(document, context=StateContext(), report=report)
    assert any(f.code == 'MATH.ROTATION_MATRIX_SO3' for f in report.findings)


def test_configuration_rejects_invalid_or_missing_mandatory_check(tmp_path):
    original = yaml.safe_load(CHECK_CONFIG.read_text(encoding='utf-8'))

    changed = []
    cfg = deepcopy(original)
    cfg['mathematical_checks'].pop(0)
    changed.append(cfg)

    cfg = deepcopy(original)
    cfg['mathematical_checks'][0]['target'] = 'subsystems.mobile_base.velocity'
    changed.append(cfg)

    cfg = deepcopy(original)
    cfg['mathematical_checks'][0]['when']['in'] = ['UNKNOWN']
    changed.append(cfg)

    cfg = deepcopy(original)
    cfg['mathematical_checks'][0]['parameters']['tolerance'] = -1
    changed.append(cfg)

    cfg = deepcopy(original)
    cfg['mathematical_checks'][0]['parameters']['tolerance'] = float('nan')
    changed.append(cfg)

    cfg = deepcopy(original)
    cfg['mathematical_checks'].append(deepcopy(cfg['mathematical_checks'][1]))
    changed.append(cfg)

    cfg = deepcopy(original)
    cfg['mathematical_checks'][0]['check'] = 'eval'
    changed.append(cfg)

    for candidate in changed:
        path = tmp_path / 'robot_state.yaml'
        path.write_text(yaml.safe_dump(candidate), encoding='utf-8')
        with pytest.raises(ConfigurationError):
            load_robot_state_check_bindings(path)


def test_duplicate_yaml_keys_rejected(tmp_path):
    raw = CHECK_CONFIG.read_text(encoding='utf-8')
    path = tmp_path / 'robot_state.yaml'
    path.write_text(raw.replace('tolerance: 0.001', 'tolerance: 0.001\n      tolerance: 0.002'))
    with pytest.raises(ConfigurationError):
        load_robot_state_check_bindings(path)


def test_schema_validation_precedes_mathematical_functions():
    document = husky()
    document['subsystems']['mobile_base']['localization']['pose']['orientation']['x'] = 5
    report = RobotStateValidator().check(document)
    assert not report.valid
    assert any(f.code == 'SCHEMA.MAXIMUM' for f in report.findings)
    assert not any(f.code == 'STATE.QUATERNION_NORM' for f in report.findings)


@pytest.mark.parametrize('value', [10**400, -(10**400), 10**200, 1e100, 1e308])
def test_extreme_numbers_fail_without_arithmetic_exceptions(value):
    quaternion = {'x': value, 'y': 0, 'z': 0, 'w': 1}
    assert check_quaternion_unit_norm(quaternion, tolerance=1e-3).status == 'FAIL'
    matrix = [[value, 0, 0], [0, 1, 0], [0, 0, 1]]
    assert check_rotation_matrix_so3(matrix, tolerance=1e-6).status == 'FAIL'

    document = husky()
    document['subsystems']['mobile_base']['velocity']['linear_x_mps'] = value
    report = RobotStateValidator().check(document)
    assert not report.valid
    assert any(f.code == 'STATE.STOPPED_VELOCITY_MISMATCH' for f in report.findings)


def test_single_yaml_controls_bindings_and_default_tolerances(tmp_path):
    """Explicit validator configuration reads both sections in one transaction."""
    config = yaml.safe_load(CHECK_CONFIG.read_text(encoding='utf-8'))
    config['motion_checks']['stopped_linear_tolerance_mps'] = 0.005
    config['mathematical_checks'][0]['parameters']['tolerance'] = 0.0001
    path = tmp_path / 'robot_state.yaml'
    path.write_text(yaml.safe_dump(config), encoding='utf-8')

    document = husky()
    base = document['subsystems']['mobile_base']
    base['motion_state'] = 'STOPPED'
    base['velocity'].update(status='KNOWN', linear_x_mps=0.02, angular_z_radps=0)
    # The packaged default 0.03 allows this observed velocity. #
    assert 'STATE.STOPPED_VELOCITY_MISMATCH' not in codes(document)

    validator = RobotStateValidator(validation_config_path=path)
    report = validator.check(document)
    assert any(f.code == 'STATE.STOPPED_VELOCITY_MISMATCH' for f in report.findings)

    # Explicit context still takes precedence over configured default tolerances. #
    report = validator.check(document, context=StateContext(stopped_linear_tolerance_mps=0.03))
    assert all(f.code != 'STATE.STOPPED_VELOCITY_MISMATCH' for f in report.findings)

    # The quaternion tolerance is also read from that same YAML document. #
    base['velocity']['linear_x_mps'] = 0
    base['localization']['pose']['orientation']['w'] = 0.9995
    report = validator.check(document)
    assert any(f.code == 'STATE.QUATERNION_NORM' for f in report.findings)


def test_only_one_active_validation_yaml_and_schema():
    assert (ROOT / 'validation_config' / 'checks' / 'robot_state.yaml').exists()
    assert not (ROOT / 'validation_config' / 'robot_state_checks.yaml').exists()
    assert (ROOT / 'schema' / 'validation' / 'robot_state_validation_config.schema.json').exists()
    assert not (ROOT / 'schema' / 'validation' / 'mathematical_checks_config.schema.json').exists()
