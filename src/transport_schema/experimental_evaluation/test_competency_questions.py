"""Offline competency-question tests complement, but do not extend, E1--E4 counts."""
from __future__ import annotations

from copy import deepcopy

import pytest

from experimental_evaluation.competency_questions import run


@pytest.mark.parametrize('question', run.load_questions(),
                         ids=lambda question: question['id'])
def test_predeclared_competency_answer(question):
    result = run.assess_question(question)
    assert result['matches_expected'], result
    assert result['assessment_scope'] == 'OFFLINE_DECLARED_INFORMATION_ONLY'


def test_competency_catalog_is_distinct_from_e1_to_e4():
    questions = run.load_questions()
    assert [question['id'] for question in questions] == [f'CQ{i}' for i in range(1, 6)]
    assert all(question['sources'] and question['expected_answer'] for question in questions)


def test_mutated_expectation_is_detected():
    question = deepcopy(run.load_questions()[0])
    question['expected_answer']['husky_base_01'] = ['manipulator']
    assert not run.assess_question(question)['matches_expected']


def test_fixture_path_cannot_escape_project():
    with pytest.raises(ValueError, match='Invalid fixture path'):
        run._read_document('../../../../etc/passwd.json')


def test_cli_reports_all_questions(tmp_path):
    assert run.main(['--strict', '--output', str(tmp_path)]) == 0
    import json
    result = json.loads((tmp_path / 'questions.json').read_text(encoding='utf-8'))
    assert result['total'] == result['matches_expected'] == 5
    assert result['not_counted_in_e1_to_e4'] is True
    assert result['runtime_admission'] == 'NOT_ASSESSED'
    assert result['physical_evidence'] == 'NOT_ASSESSED'
    assert (tmp_path / 'questions.csv').is_file()


def test_spatial_reference_mismatch_is_not_silently_accepted():
    question = next(item for item in run.load_questions() if item['id'] == 'CQ3')
    documents = [run._read_document(name) for name in question['sources']]
    changed = deepcopy(documents)
    changed[2]['assets']['occupancy_2d']['frame_id'] = 'other_map'
    answer = run._answer_navigation_spatial_reference(changed)
    assert not answer['declared_references_match']
    assert not answer['registration_verified']


def test_missing_delivery_gate_requirement_is_not_silently_accepted():
    question = next(item for item in run.load_questions() if item['id'] == 'CQ5')
    documents = [run._read_document(name) for name in question['sources']]
    changed = deepcopy(documents)
    gate = next(item for item in changed[1]['gates'] if item['gate'] == 'task_completion')
    gate['requirements'].remove('req_14_payload_at_destination')
    answer = run._answer_transport_verification_requirements(changed)
    assert not answer['delivery_requirements_in_completion_gate']
    assert not answer['execution_evidence_assessed']
