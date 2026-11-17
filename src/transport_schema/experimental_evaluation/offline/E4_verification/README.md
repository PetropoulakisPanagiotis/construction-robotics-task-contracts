# E4 — Verification gates and task-level outcomes (50 cases)

**Research question:** Does provided evidence justify an outcome claim when the
executor is reported as COMPLETED?

The deliberately naive comparator accepts a reported `COMPLETED` string,
without checking identity, stage sequence, checkpoint, trust or observations.
The proposed calls existing APIs on synthetic records:

- **42 gate cases:** `VerificationGateEvaluator.evaluate()` on transport task,
  policy and rules with simulated PASS/FAIL/UNKNOWN and evidence. Cases include
  trusted PASS controls, advisory warnings, missing checks, missing observations,
  mismatched execution/revision and untrusted evidence.
- **8 task-outcome cases:** `TaskOutcomeEvaluator.evaluate()` replays example
  navigation feedback; missing, stale, foreign and incomplete stage reports
  prevent `VERIFIED_COMPLETED`. These do not assert actual successful delivery.

**Metrics:** false completion acceptance on annotated insufficient evidence;
correct rejection/deferral; and acceptance of explicitly sufficient *synthetic*
assessments. Gate `READY` is a policy decision, **not** task `VERIFIED_COMPLETED`.
The eight task-outcome cases are negative/uncertain controls, not a demonstration
of positive physically evidenced completion. Evidence trust IDs are simulated
external assertions; this benchmark does not authenticate a person or sensor.
