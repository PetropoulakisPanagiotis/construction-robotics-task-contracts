# Application-oriented competency questions (RQ1)

This **separate, fixture-backed assessment** tests whether representative
robot-task information questions can be answered from the contract model.
It follows the competency-question approach to assessing representational
adequacy, but does **not** use RDF, SHACL or ontological reasoning.

Run from the `transport_schema` package root:

```bash
python -m experimental_evaluation.competency_questions.run --strict
python -m pytest -q experimental_evaluation/test_competency_questions.py
```

Five **predeclared** questions use existing JSON examples and E2 fixtures.
The expected answers are fixed in `questions.json` before execution; no
expected result is generated from an observed validator decision.

| ID | What is assessed | Evidence / boundary |
|---|---|---|
| CQ1 | Heterogeneous subsystem compositions | Three illustrative robot profiles share the Robot Profile schema; this is not an onboarding benchmark for unseen physical robots. |
| CQ2 | Navigation requirements and sensing | Dependency and sensor bindings resolve to declared profile entries, without claiming fresh runtime observations. |
| CQ3 | Navigation task to semantic zone and map asset | References, revision and frame strings agree; actual map registration and physical localization are not verified. |
| CQ4 | Task-dependent properties | Navigation, inspection and transport instances pass one common task schema with different task-specific content. |
| CQ5 | Outcome requirements for transport | One load unit is connected to delivery requirements and a completion gate; evidence availability is not assessed. |

Outputs `results/competency_questions/questions.json` and `.csv` preserve
observed and independently predefined answers plus a fixture digest.

**Interpretation:** Matching all five expected answers is narrow evidence of
representation/queryability on the included examples, not of complete ontology
coverage, arbitrary robot integration, external data provenance, or robot-local
safety. The CQs are *not* added to the 250 frozen E1--E4 perturbation cases;
the E1--E4 baseline comparisons and production API remain unchanged.
