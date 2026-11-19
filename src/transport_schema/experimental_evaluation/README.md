# Offline experimental evaluation (E1–E4)

Controlled comparisons over **250 synthetic cases** using the existing Backbone
v3.23.0 validation, resolution and verification APIs. No production code, ROS 2
node, robot command or authoritative runtime-admission checker is altered.

From the repository root, activate `.venv` and run:

```bash
python -m experimental_evaluation.run --experiment all --strict
python -m experimental_evaluation.run --experiment E2 --strict
python -m experimental_evaluation.run --experiment E3 --strict
python -m experimental_evaluation.run --experiment E4 --strict
python -m pytest -q src/transport_schema/experimental_evaluation/test_offline.py
```

`--experiment` accepts `E1`, `E2`, `E3`, `E4`, full family names, or `all`;
`--no-progress` disables the dependency-free terminal indicator. JSON and CSV
reports go to `src/transport_schema/experimental_evaluation/results/offline/` unless `--output` is
specified. Outputs include dataset SHA-256, deterministic expectation agreements,
per-case decisions and diagnostics. The median case time includes fixture I/O
and both methods; **it is not separate validator runtime**.

| Experiment | Cases | Baseline | Proposed API | Main measure |
|---|---:|---|---|---|
| E1: L1 vs L1+L2 | 100 | Schema only | Existing local checks | Detection, false acceptance/rejection |
| E2: L1+L2 vs L1–L4 | 50 | Structural + local | `TaskContractValidator` | Incompatibilities, unresolved |
| E3: resolution/revalidation | 50 | Unmodified snapshot | `ResolutionEngine` | Candidate correctness, abstention |
| E4: evidence/outcome | 50 | Naive COMPLETED | `VerificationGateEvaluator`, `TaskOutcomeEvaluator` | False completion, correct acceptance |

E2 additionally reports **an L3 diagnostic projection** of the full validator's
finding codes. There is no independent L3-only API in this version; treat it as
an analytical comparison, **not** a standalone experimental ablation. E3's
post-resolution checks do not attest hardware or substitute for E2 cross-contract
screening. E4's 42 policy-gate tests and 8 task-outcome tests have distinct
acceptance semantics; do not equate `READY` with `VERIFIED_COMPLETED`.

Cases are represented as `cases/E?_NNN.json` plus `fixtures/`, with predeclared
`expected.json` labels, inspected candidate fields and required finding codes.
The shared runner invokes **existing APIs** and never derives expected labels
from outputs. The dataset is synthetic, deliberately stress-weighted and
contains related perturbations of common fixtures; these rates are controlled
case coverage, not statistical field accuracy. No dataset tests runtime task
admission, physical payload identity, hardware limits, sensor authenticity or
real delivery success. Only `experimental_evaluation/` is updated.

See each `offline/E?/README.md` for scoped mechanisms and examples. Paper-ready
text and the revised Table 3 appear in `paper_offline_results.tex`.

## Representational coverage (competency questions, separate from E1--E4)

Five predeclared application-oriented competency questions assess whether the
contract examples can express and connect information needed by representative
robot-task applications. Run independently:

```bash
python -m experimental_evaluation.competency_questions.run --strict
python -m pytest -q experimental_evaluation/test_competency_questions.py
```

See `competency_questions/README.md`. These five *questions* are not additional
E1--E4 cases and do not change the frozen total of 250 cases. Successful
answers establish only fixture-level representational coverage, not general
extensibility, operational compatibility, or verified physical outcomes.
