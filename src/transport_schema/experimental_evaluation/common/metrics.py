"""Score predeclared offline labels; never equate offline checks with robot admission."""
from __future__ import annotations

from statistics import median


def summarize(rows: list[dict]) -> dict:
    if not rows:
        raise ValueError('Cannot summarize empty evaluation')
    correct_baseline = sum(r['baseline_match'] for r in rows)
    correct_proposed = sum(r['proposed_match'] for r in rows)
    latency = [r['elapsed_ms'] for r in rows]
    family = rows[0]['family']
    if any(row['family'] != family for row in rows):
        raise ValueError('Metrics require one experiment family')
    result = {
        'cases': len(rows), 'baseline_reproduced': correct_baseline,
        'proposed_expected_match': correct_proposed,
        'baseline_reproduction_rate': round(correct_baseline / len(rows), 4),
        'proposed_expected_match_rate': round(correct_proposed / len(rows), 4),
        'median_case_ms': round(median(latency), 3),
        'max_case_ms': round(max(latency), 3),
        'evaluation_errors': [r['case_id'] for r in rows if 'evaluator_error' in r],
        'disagreements': [r['case_id'] for r in rows if not r['proposed_match']],
    }
    # These operationally meaningful metrics use the independently annotated
    # expected classifications, not reported results, as ground truth.
    if family in ('E1_structural_local', 'E2_cross_contract'):
        actual_rejected = [r for r in rows if r['expected_proposed'] == 'REJECTED']
        actual_unresolved = [r for r in rows if r['expected_proposed'] == 'REVIEW_REQUIRED']
        result.update({
            'expected_rejections': len(actual_rejected),
            'baseline_false_accepts': sum(r['baseline'] == 'VALID' for r in actual_rejected),
            'proposed_false_accepts': sum(r['proposed'] == 'VALID' for r in actual_rejected),
            'baseline_unknown_as_valid': sum(r['baseline'] == 'VALID' for r in actual_unresolved),
            'proposed_unknown_as_valid': sum(r['proposed'] == 'VALID' for r in actual_unresolved),
        })
    if family == 'E1_structural_local':
        # Rejection is the positive classification; REVIEW_REQUIRED is neither
        # VALID nor a correct rejection for these prelabelled E1 cases.
        invalid = [row for row in rows if row['category'] != 'valid']
        valid = [row for row in rows if row['category'] == 'valid']
        if not invalid or not valid:
            raise ValueError('E1 metrics require both valid and invalid controls')
        result['e1_detection'] = {
            'valid_controls': len(valid), 'invalid_cases': len(invalid),
            'schema_invalid': sum(row['category'] == 'schema_invalid' for row in invalid),
            'schema_valid_local_invalid': sum(row['category'] == 'local_invalid' for row in invalid),
        }
        for method in ('baseline', 'proposed'):
            detected = sum(row[method] == 'REJECTED' for row in invalid)
            false_accepts = sum(row[method] == 'VALID' for row in invalid)
            false_rejects = sum(row[method] == 'REJECTED' for row in valid)
            result['e1_detection'][method] = {
                'detected_invalid': detected,
                'invalid_detection_rate': round(detected / len(invalid), 4),
                'false_accepts': false_accepts,
                'false_acceptance_rate': round(false_accepts / len(invalid), 4),
                'false_rejects': false_rejects,
                'false_rejection_rate': round(false_rejects / len(valid), 4),
            }
        result['e1_by_contract'] = {}
        for kind in sorted({row['kind'] for row in rows}):
            group = [row for row in rows if row['kind'] == kind]
            invalid_group = [row for row in group if row['category'] != 'valid']
            result['e1_by_contract'][kind] = {
                'cases': len(group),
                'invalid': len(invalid_group),
                'baseline_detected': sum(row['baseline'] == 'REJECTED' for row in invalid_group),
                'proposed_detected': sum(row['proposed'] == 'REJECTED' for row in invalid_group),
            }
    if family == 'E2_cross_contract':
        incompatible = [r for r in rows if r['expected_proposed'] == 'REJECTED']
        unresolved = [r for r in rows if r['expected_proposed'] == 'REVIEW_REQUIRED']
        result['e2_screening'] = {
            'incompatible_cases': len(incompatible), 'unresolved_cases': len(unresolved),
            'l3_projection_is_standalone': False,
        }
        for label, key in (('l1_l2', 'baseline'), ('l3_diagnostic_projection', 'l3_projection'),
                           ('l1_l4_full', 'proposed')):
            result['e2_screening'][label] = {
                'detected_incompatibilities': sum(r.get(key) == 'REJECTED' for r in incompatible),
                'false_accepts': sum(r.get(key) == 'VALID' for r in incompatible),
                'correct_unresolved': sum(r.get(key) == 'REVIEW_REQUIRED' for r in unresolved),
            }
    if family == 'E3_resolution':
        # A field left absent when no authorized source exists is a correct abstention,
        # not a failed attempt to maximize snapshot acceptance.
        abstain = [r for r in rows if r.get('category') == 'abstention']
        asserted = sum(any(value.get('present') for value in r['observed_paths'].values())
                       for r in abstain)
        result['e3_resolution'] = {
            'cases': len(rows),
            'correct_candidate_and_snapshot': sum(r['proposed_match'] for r in rows),
            'abstention_cases': len(abstain),
            'correct_abstentions': len(abstain) - asserted,
            'unsupported_field_assertions': asserted,
        }
    if family == 'E4_verification':
        # The gate reports READY; the task-level evaluator must report VERIFIED_COMPLETED.
        def accepted(row, key):
            return (row[key] == 'VERIFIED_COMPLETED' if row.get('pathway') == 'outcome'
                    else row[key] in ('READY', 'READY_WITH_WARNINGS'))
        incomplete = [r for r in rows if not accepted(r, 'expected_proposed')]
        sufficient = [r for r in rows if accepted(r, 'expected_proposed')]
        result['e4_outcomes'] = {
            'gate_cases': sum(r.get('pathway') == 'gate' for r in rows),
            'task_outcome_cases': sum(r.get('pathway') == 'outcome' for r in rows),
            'insufficient_evidence_cases': len(incomplete),
            'reported_completed_for_insufficient_cases': sum(
                r['baseline'] == 'COMPLETED' for r in incomplete),
            'proposed_false_completion': sum(accepted(r, 'proposed') for r in incomplete),
            'sufficient_assessment_cases': len(sufficient),
            'correctly_accepted_sufficient': sum(accepted(r, 'proposed') for r in sufficient),
        }
    return result
