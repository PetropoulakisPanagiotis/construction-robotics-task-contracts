"""Deterministic, read-only verification gates; never an actuator or safety permit."""
from __future__ import annotations

from collections import Counter
from math import isfinite
from typing import Any, Mapping, Sequence

from ..timestamps import parse_timestamp
from ..validation.schema_validator import SchemaValidator
from ..validation.verification_policy_validator import VerificationPolicyValidator


class VerificationGateEvaluator:
    """Apply revisioned handling to independently assessed physical checks."""

    def __init__(self):
        self.schemas = SchemaValidator()

    def evaluate(self, policy: Mapping[str, Any], task: Mapping[str, Any],
                 checks: Sequence[Mapping[str, Any]], *,
                 rules: Mapping[str, Mapping[str, Any]], execution_id: str,
                 max_age_s: float, started_at: str, evaluated_at: str,
                 observations: Sequence[Mapping[str, Any]] = (),
                 trusted_evidence_ids: frozenset[str] = frozenset(),
                 reviews: Sequence[Mapping[str, Any]] = (),
                 trusted_review_ids: frozenset[str] = frozenset(),
                 authorized_review_actors: frozenset[str] = frozenset(),
                 checkpoint_times: Mapping[str, str] | None = None) -> dict[str, Any]:
        """Trust sets must come from external ingestion/authentication, not submitted JSON."""
        if policy.get('schema_version') not in ('1.3', '1.4') or not self.schemas.check(
                policy, 'verification_policy.schema.json').valid:
            raise ValueError('Validated verification policy revision required')
        if not VerificationPolicyValidator(self.schemas).check(policy, task, rules=rules).valid:
            raise ValueError('Inconsistent verification policy, enabled checks or gate coverage')
        if task.get('verification_policy_ref') != {
                'policy_id': policy['policy_id'], 'policy_revision': policy['policy_revision']}:
            raise ValueError('Verification policy does not match the immutable task reference')
        start, now = parse_timestamp(started_at), parse_timestamp(evaluated_at)
        if start > now or not execution_id:
            raise ValueError('Valid execution ID and evaluation interval required')
        checkpoint_times = checkpoint_times or {}
        for stamp in checkpoint_times.values():
            if not start <= parse_timestamp(stamp) <= now:
                raise ValueError('Checkpoint time outside execution interval')
        if (not isinstance(max_age_s, (int, float)) or isinstance(max_age_s, bool) or
                not isfinite(max_age_s) or max_age_s <= 0):
            raise ValueError('Explicit positive evidence/review freshness limit required')

        indexed = {}
        for item in checks:
            if (not isinstance(item, Mapping) or
                    not isinstance(item.get('checkpoint'), str) or
                    not isinstance(item.get('checks'), (list, tuple))):
                raise ValueError('Malformed checkpoint check assessment')
            for check in item.get('checks', []):
                if not isinstance(check, Mapping) or not isinstance(check.get('check_id'), str):
                    raise ValueError('Malformed verification check assessment')
                key = (item['checkpoint'], check['check_id'])
                if key in indexed:
                    # Ambiguous check identity is never accepted as PASS.
                    indexed[key] = {'status': 'UNKNOWN', 'evidence_ids': (),
                                    'reason': 'Conflicting check results'}
                else:
                    indexed[key] = check
        observations_by_id = {}
        for item in observations:
            if not isinstance(item, Mapping):
                continue
            eid = item.get('evidence_id')
            if isinstance(eid, str) and eid in trusted_evidence_ids:
                if eid in observations_by_id:
                    # Replayed/conflicting identity cannot establish provenance.
                    observations_by_id[eid] = None
                else:
                    observations_by_id[eid] = item
        reviews_by_requirement = {}
        rejected_reviews = {}
        review_counts = Counter(review.get('review_id') for review in reviews
                                if isinstance(review, Mapping) and
                                isinstance(review.get('review_id'), str))
        for review in reviews:
            report = self.schemas.check(review, 'verification_review.schema.json')
            if not report.valid:
                continue
            identity = review['review_id']
            if review_counts[identity] != 1:
                # Conflicting or replayed review IDs cannot authorize any requirement.
                continue
            if (identity not in trusted_review_ids or
                    review['actor_id'] not in authorized_review_actors or
                    any(review.get(k) != value for k, value in (
                        ('task_id', task['task_id']), ('task_revision', task['task_revision']),
                        ('execution_id', execution_id), ('policy_id', policy['policy_id']),
                        ('policy_revision', policy['policy_revision'])))):
                continue
            try:
                reviewed_at = parse_timestamp(review['reviewed_at'])
            except (ValueError, TypeError):
                continue
            if start <= reviewed_at <= now:
                if review['decision'] == 'REJECTED':
                    rejected_reviews.setdefault(review['requirement_id'], []).append(reviewed_at)
                else:
                    reviews_by_requirement.setdefault(review['requirement_id'], []).append(review)

        expected_targets = VerificationPolicyValidator._targets(task)
        results = {}
        active = set()

        def assess(req: Mapping[str, Any]) -> dict[str, Any]:
            rid = req['requirement_id']
            if rid in results:
                return results[rid]
            if rid in active:
                raise ValueError('Cyclic verification-policy dependency')
            active.add(rid)
            key = VerificationPolicyValidator._target_key(req)
            _, phase, checkpoint = expected_targets[key[:-1]]
            as_of = parse_timestamp(checkpoint_times[checkpoint]) if checkpoint in checkpoint_times else now
            evidence = indexed.get((checkpoint, key[-1]), {})
            status = evidence.get('status', 'UNKNOWN')
            if status not in ('PASS', 'FAIL', 'UNKNOWN'):
                status = 'UNKNOWN'
            ids = evidence.get('evidence_ids') or ()
            if not isinstance(ids, (list, tuple)):
                ids = ()
            sources = [observations_by_id.get(eid) if isinstance(eid, str) else None
                       for eid in ids]
            # Every authenticated source must also belong to this exact run,
            # checkpoint and check, and fall within the execution interval.
            provenance = bool(ids) and all(source is not None for source in sources)
            if provenance:
                for source in sources:
                    try:
                        sampled = parse_timestamp(source['observed_at'])
                        if (source.get('task_id') != task['task_id'] or
                                source.get('task_revision') != task['task_revision'] or
                                source.get('execution_id') != execution_id or
                                source.get('robot_id') != task['robot_id'] or
                                source.get('phase') != phase or
                                source.get('check_id') != key[-1] or
                                source.get('checkpoint') != checkpoint or
                                not start <= sampled <= as_of or
                                (as_of - sampled).total_seconds() > max_age_s):
                            provenance = False
                            break
                    except (KeyError, TypeError, ValueError):
                        provenance = False
                        break
            if provenance:
                for verifier in req['required_verifiers']:
                    field = 'robot_id' if verifier['type'] == 'robot' else 'actor_id'
                    if not any(source.get(field) == verifier[field] for source in sources):
                        provenance = False
                        break
            if status == 'PASS' and not provenance:
                status = 'UNKNOWN'
            dependencies = [assess(requirements[dep]) for dep in req['depends_on']]
            eligible = all(dep['accepted'] for dep in dependencies)
            ordered = True
            if dependencies and eligible:
                try:
                    first = min(parse_timestamp(source['observed_at']) for source in sources)
                    last = max(dep['accepted_at'] for dep in dependencies)
                    ordered = last < first
                except (ValueError, KeyError, TypeError):
                    ordered = False
            accepted = status == 'PASS' and provenance and eligible and ordered
            accepted_at = None
            if accepted:
                try:
                    accepted_at = max(parse_timestamp(source['observed_at']) for source in sources)
                except (ValueError, KeyError, TypeError):
                    accepted = False
            level = req['handling']['level']
            # Reviewed exceptions are valid only for non-protected requirements.
            # A signed decision cannot turn unknown load retention or identity into PASS.
            review = reviews_by_requirement.get(rid, [])
            review_id = None
            if (not accepted and level == 'review_required' and
                    not VerificationPolicyValidator.is_protected(task, req['target'])):
                eligible_reviews = [r for r in review if
                                    parse_timestamp(r['reviewed_at']) <= as_of and
                                    (as_of - parse_timestamp(r['reviewed_at'])).total_seconds() <= max_age_s]
                if len(eligible_reviews) == 1 and eligible:
                    reviewed = parse_timestamp(review[0]['reviewed_at'])
                    previous = ([dep['accepted_at'] for dep in dependencies] +
                                [parse_timestamp(source['observed_at']) for source in sources]
                                if provenance else [dep['accepted_at'] for dep in dependencies])
                    if ((not previous or reviewed > max(previous)) and
                            not any(rejected >= reviewed for rejected in
                                    rejected_reviews.get(rid, []))):
                        accepted = True
                        accepted_at = reviewed
                        review_id = eligible_reviews[0]['review_id']
            outcome = {'requirement_id': rid, 'assessment': status, 'handling': level,
                       'accepted': accepted, 'eligible': eligible,
                       'evidence_ids': list(ids), 'review_id': review_id,
                       'accepted_at': accepted_at, 'checkpoint_at': as_of}
            results[rid] = outcome
            active.remove(rid)
            return outcome

        requirements = {r['requirement_id']: r for r in policy['requirements']}
        if len(requirements) != len(policy['requirements']):
            raise ValueError('Duplicate verification requirement ID')
        for req in policy['requirements']:
            assess(req)
        def awaiting_review(rid: str) -> bool:
            item = results[rid]
            if item['accepted'] or item['assessment'] != 'PASS':
                return False
            deps = [dep for dep in requirements[rid]['depends_on'] if not results[dep]['accepted']]
            return bool(deps) and all(
                (results[dep]['handling'] == 'review_required' or awaiting_review(dep))
                for dep in deps)

        gates = []
        rank = {'READY': 0, 'READY_WITH_WARNINGS': 1, 'REVIEW_REQUIRED': 2, 'BLOCKED': 3}
        for gate in policy['gates']:
            members = [results[rid] for rid in gate['requirements']]
            blocking = [m['requirement_id'] for m in members if
                        m['handling'] == 'blocking' and not m['accepted'] and
                        not awaiting_review(m['requirement_id'])]
            pending = [m['requirement_id'] for m in members if
                       m['handling'] == 'review_required' and not m['accepted']]
            warnings = [m['requirement_id'] for m in members if
                        (m['handling'] == 'advisory' and not m['accepted']) or
                        (m['handling'] == 'review_required' and m['review_id'])]
            decision = ('BLOCKED' if blocking else 'REVIEW_REQUIRED' if pending else
                        'READY_WITH_WARNINGS' if warnings else 'READY')
            gates.append({'gate': gate['gate'], 'decision': decision,
                          'blocking': blocking, 'pending_review': pending, 'warnings': warnings})
        overall = max((g['decision'] for g in gates), key=rank.__getitem__)
        output_requirements = []
        for req in policy['requirements']:
            item = dict(results[req['requirement_id']])
            item['accepted_at'] = item['accepted_at'].isoformat() if item['accepted_at'] else None
            item['checkpoint_at'] = item['checkpoint_at'].isoformat()
            output_requirements.append(item)
        return {'policy_id': policy['policy_id'], 'policy_revision': policy['policy_revision'],
                'task_id': task['task_id'], 'task_revision': task['task_revision'],
                'execution_id': execution_id, 'decision': overall,
                'gates': gates, 'requirements': output_requirements,
                'runtime_admission': 'NOT_ASSESSED'}
