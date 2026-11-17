"""Frozen scientific cases, independent of the production regression suite."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path

import pytest

from experimental_evaluation.common.cases import FAMILIES, ROOT, dataset_digest, fixture, load_cases, patch
from experimental_evaluation.common.metrics import summarize
from experimental_evaluation.common.runner import evaluate_case


CASES = [
    pytest.param(family, case, expected, id=case['case_id'])
    for family in FAMILIES for case, expected in load_cases(family)
]


@pytest.mark.parametrize(('family', 'count'), list(zip(FAMILIES, (100, 50, 50, 50))))
def test_case_catalog_count(family, count):
    cases = load_cases(family)
    assert len(cases) == count
    assert len({c['case_id'] for c, _ in cases}) == count


@pytest.mark.parametrize(('family', 'case', 'expected'), CASES)
def test_case_against_independent_expectation(family, case, expected):
    observed = evaluate_case(family, case, expected)
    assert observed['runtime_admission'] == 'NOT_ASSESSED'
    assert observed['baseline_match'], observed
    assert observed['proposed_match'], observed


def test_fixture_loading_is_confined_to_family():
    with pytest.raises(ValueError, match='escapes'):
        fixture('E1_structural_local', '../../../../README.md')
    with pytest.raises(ValueError, match='Unknown experiment'):
        load_cases('E9_unknown')


def test_changes_never_mutate_frozen_input():
    frozen = fixture('E1_structural_local', 'state.json')
    original = deepcopy(frozen)
    changed = patch(frozen, [{'op': 'set', 'path': '/robot_id', 'value': 'other'}])
    assert changed['robot_id'] == 'other'
    assert frozen == original


def test_metrics_preserve_unknown_and_false_accepts():
    rows = [
        {'family': 'E2_cross_contract', 'case_id': 'a', 'baseline': 'VALID',
         'proposed': 'REVIEW_REQUIRED', 'expected_proposed': 'REVIEW_REQUIRED',
         'baseline_match': True, 'proposed_match': True, 'elapsed_ms': 1},
        {'family': 'E2_cross_contract', 'case_id': 'b', 'baseline': 'VALID',
         'proposed': 'REJECTED', 'expected_proposed': 'REJECTED',
         'baseline_match': True, 'proposed_match': True, 'elapsed_ms': 2},
    ]
    result = summarize(rows)
    assert result['baseline_false_accepts'] == 1
    assert result['baseline_unknown_as_valid'] == 1
    assert result['proposed_false_accepts'] == 0
    assert result['proposed_unknown_as_valid'] == 0


def test_dataset_hash_is_stable():
    assert dataset_digest('E1_structural_local') == dataset_digest('E1_structural_local')
    assert len(dataset_digest('E4_verification')) == 64


def test_progress_output_includes_completed_cases(capsys):
    from experimental_evaluation.run import _progress

    _progress('all', 0, 250)
    _progress('all | E2_cross_contract 5/50', 105, 250, 'case_demo', 'ERROR')
    _progress('E4_verification', 20, 20, 'E4_020', 'OK')
    output = capsys.readouterr().out
    assert '0/250' in output
    assert '105/250' in output and 'case_demo: ERROR' in output
    assert '20/20 (100%)' in output
    _progress('E4_verification', 1, 20, 'E4_001', 'OK', tty=True)
    assert '\r' in capsys.readouterr().out


def test_cli_progress_can_be_disabled(monkeypatch, tmp_path, capsys):
    from experimental_evaluation import run

    monkeypatch.setattr(run, 'load_cases', lambda family: [({'case_id': 'E4_001'}, {})])
    monkeypatch.setattr(run, 'evaluate_case', lambda family, case, expected: {
        'case_id': case['case_id'], 'family': family,
        'baseline': 'COMPLETED', 'proposed': 'READY',
        'expected_baseline': 'COMPLETED', 'expected_proposed': 'READY',
        'baseline_match': True, 'proposed_match': True, 'elapsed_ms': 0.1,
    })
    assert run.main(['--experiment', 'E4', '--output', str(tmp_path)]) == 0
    assert '1/1 (100%)' in capsys.readouterr().out
    assert run.main(['--experiment', 'E4_verification', '--output', str(tmp_path),
                     '--no-progress']) == 0
    output = capsys.readouterr().out
    assert '1/1 (100%)' not in output
    assert 'E4_verification: 1/1 matched' in output


def test_e1_local_scope_and_case_distribution():
    from collections import Counter
    cases = load_cases('E1_structural_local')
    assert Counter(case['category'] for case, _ in cases) == {
        'valid': 25, 'schema_invalid': 25, 'local_invalid': 50}
    assert len({case['kind'] for case, _ in cases}) == 9
    for case, expected in cases:
        assert case['category'] == expected['category']
        assert case['kind'] == expected['kind']
        assert 'context' not in case and 'companions' not in case
        assert case['fixture'] in ('state.json', case['kind'] + '.json')
        if case['category'] == 'local_invalid':
            assert expected['baseline'] == 'VALID'
            assert expected['proposed'] == 'REJECTED'
            assert expected['required_findings']


def test_e1_basic_metric_denominators():
    rows = [
        {'family':'E1_structural_local', 'kind':'feedback', 'case_id':'valid',
         'category':'valid','baseline':'VALID','proposed':'VALID',
         'expected_proposed':'VALID',
         'baseline_match':True,'proposed_match':True,'elapsed_ms':1},
        {'family':'E1_structural_local', 'kind':'feedback', 'case_id':'schema',
         'category':'schema_invalid','baseline':'REJECTED','proposed':'REJECTED',
         'expected_proposed':'REJECTED','baseline_match':True,'proposed_match':True,
         'elapsed_ms':1},
        {'family':'E1_structural_local', 'kind':'feedback', 'case_id':'local',
         'category':'local_invalid','baseline':'VALID','proposed':'REJECTED',
         'expected_proposed':'REJECTED','baseline_match':True,'proposed_match':True,
         'elapsed_ms':1},
    ]
    result = summarize(rows)['e1_detection']
    assert result['invalid_cases'] == 2
    assert result['baseline']['invalid_detection_rate'] == 0.5
    assert result['baseline']['false_acceptance_rate'] == 0.5
    assert result['proposed']['invalid_detection_rate'] == 1.0
    assert result['proposed']['false_rejection_rate'] == 0.0


def test_e2_diagnostic_projection_is_explicit():
    family, records = 'E2_cross_contract', load_cases('E2_cross_contract')
    row = evaluate_case(family, *records[0])
    assert row['l3_projection_is_standalone'] is False
    assert row['l3_projection'] in ('VALID', 'REJECTED', 'REVIEW_REQUIRED')


def test_e3_missing_required_fields_do_not_become_verified_values():
    records = load_cases('E3_resolution')
    for case, expected in records[18:21]:
        result = evaluate_case('E3_resolution', case, expected)
        assert result['proposed_match']
        assert all(not value['present'] for value in result['observed_paths'].values())


def test_e4_task_outcome_is_not_a_policy_gate():
    cases = load_cases('E4_verification')
    case, expected = cases[42]
    result = evaluate_case('E4_verification', case, expected)
    assert result['pathway'] == 'outcome'
    assert result['proposed'] == 'REPORTED_COMPLETE_UNVERIFIED'
    assert result['runtime_admission'] == 'NOT_ASSESSED'
