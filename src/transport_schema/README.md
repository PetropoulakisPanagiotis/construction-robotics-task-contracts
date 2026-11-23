# Backbone Information Contracts

**Package:** `backbone-contracts` · **Release:** `3.23.0` · Python 3.10+ · offline contracts and validation library

This package models, validates and reviews the information exchanged between a construction Information Backbone and robot executors. It does **not** command actuators or certify hardware safety. The robot and its local safety system retain control of movement, emergency stops and physical load handling.

## Start here

From the repository root (the directory containing `pyproject.toml`):

```bash
python -m pip install -e '.[test]'
python -m pytest -q
backbone-contract --help
backbone-contract validate robot_state src/transport_schema/examples/robot_states/robot_state.husky_fixed.json
backbone-contract validate verification_policy src/transport_schema/examples/policy_workflow/transport.policy.json
backbone-contract check-task --help
backbone-contract evaluate-task --help
```

`validate` checks structure and applicable local/companion constraints. Task validation without its referenced policy intentionally returns `REVIEW_REQUIRED`. Full task consistency and runtime feasibility require the related profiles, rules, zones, resources and an authoritative execution context; an offline schema-valid document is **not** an approved mission. Use `check-task` with actual companion documents to inspect consistency. `evaluate-task` never authenticates evidence supplied by offline files.

## Contract reading order

| Order | Contract or responsibility | Source |
|---|---|---|
| 1 | Robot capabilities, fixed equipment, carriers and physical limits | `schema/robot_profile/`, `schema/capabilities/`, `examples/robot_profiles/` |
| 2 | Separate, revisioned authorized operating context | `schema/operating_context/`, `examples/operating_contexts/` |
| 3 | Robot state: health, source timestamps, motion and frame-relative pose | `schema/robot_state/`, `examples/robot_states/` |
| 4 | Semantic zones and permissions | `schema/semantic_zones/`, `examples/semantic_zones/` |
| 5 | Navigation/environment map assets, frames and exact revisions | `schema/environment_resources/`, `examples/environment_resources/` |
| 6 | Spatial registration declarations between BIM and navigation frames | `schema/spatial_registration/`, `examples/spatial_registrations/` |
| 7 | Verification rules: enabled physical checks and comparisons | `schema/verification_rules/verification_rule.schema.json`, `examples/verification_rules/` |
| 8 | Verification policies: per-task requirements, dependencies, handling and gates | `schema/task_contracts/verification_policy.schema.json`, `examples/verification_policies/` |
| 9 | Issue policies and responses | `schema/task_contracts/issue_policies.schema.json`, `examples/issue_policies/` |
| 10 | Navigation, transport, inspection, lifting and composite task contracts | `schema/task_contracts/task.schema.json`, `examples/tasks/` |
| 11 | Commands, stage feedback, observation evidence and human review records | `schema/task_contracts/`, `examples/commands/`, `examples/feedback/` |

The contract files are **JSON examples, not JSON Schemas**; only files ending `.schema.json` define structural validation. A schema-valid sample does not prove any hardware measurement, safety margin, authorization or authenticated observation.

## Verification policy and task completion

Executable navigation, transport and inspection tasks use `schema_version: "1.8"` and must reference a revisioned verification policy. A policy uses `schema_version: "1.3"` and must cover every enabled verification-rule check at the correct checkpoint. Composite tasks use `schema_version: "1.9"` with `steps` and `depends_on`; verified child outcomes are mandatory by evaluator design, without a separate parent completion flag or parent actuator stages.

Individual check assessments remain `PASS`, `FAIL`, `UNKNOWN`. The policy-level `handling.level` is `blocking`, `review_required`, or `advisory`; the deterministic gate result is `READY`, `READY_WITH_WARNINGS`, `REVIEW_REQUIRED`, or `BLOCKED`. Warnings never rewrite a failed/unknown physical assessment. Independent requirements may be eligible concurrently; `depends_on` restricts execution order and accepted evidence timestamps.

Physical safety conditions cannot be weakened by `advisory` or a human review. Transport loading requires enabled presence, identity and retention checks. Verified delivery requires **positive payload-at-destination or authorized handover evidence** for every load unit, plus execution-bound receipts. Neither arrival nor an empty carrier is proof of delivery. Missing, stale, ambiguous or untrusted observations remain unresolved. `allow_advisory_warnings` is not a valid field.

The modular Python interfaces are:

```python
from backbone_contracts.validation.verification_policy_validator import VerificationPolicyValidator
from backbone_contracts.verification.policy_gates import VerificationGateEvaluator
from backbone_contracts.verification.task_outcome import TaskOutcomeEvaluator

policy_report = VerificationPolicyValidator().check(policy, task, rules=rule_index)
# Only a deployed, authenticated ingestion service can supply trusted evidence/reviews.
# A gate READY decision never overrides robot-local admission and safety.
```

See `examples/policy_workflow/` for a complete illustrative task, policy and linked rules, and `docs/VERIFICATION_POLICY_GATES.md` for required evidence/review provenance. The `examples/verification_policies/policy.*.json` documents correspond to the ordinary executable examples. Files explicitly named `*.schema_only.json` demonstrate document structure but intentionally omit complete cross-file/hardware assurances; they must not be executed.

## Offline transport load-capacity check (v3.23.0)

`TaskContractValidator` compares a transport task's declared `payload.total_mass_kg`
with its selected carrier's `carrier_properties.payload_limits.max_total_payload_mass_kg`
from the supplied Robot Profile. A known excess produces
`TASK.PAYLOAD_CAPACITY_EXCEEDED` (`REJECTED`); an unknown carrier limit produces
`TASK.PAYLOAD_LIMIT_UNKNOWN` (`REVIEW_REQUIRED`), and unknown task mass retains
`TASK.PAYLOAD_MASS`. An undeclared carrier remains `TASK.CARRIER_UNKNOWN`.
No mass-capacity check is possible without a matching profile and carrier.
The existing Python/CLI and GUI validation pathways expose these findings through
`ValidationReport`; no separate screening engine is required.

The GUI **New JSON** menu includes a matching pair of *fictional test fixtures*:
`screening/transport.capacity_exceeded.fixture.json` (30 kg) and
`screening/robot_profile.capacity.fixture.json` (20 kg). Load both to demonstrate
capacity rejection without changing the genuine Husky profile, whose limit remains
unknown. These are declared values, **not authenticated hardware capacities**.
A satisfied comparison does not establish load distribution, retention, stability,
motion-limit compatibility, or runtime admission. Those require independent checks.

## Payload evidence provider ownership

`material_transport` requires `navigation` and `payload_assessment` but declares
no `verification_support` of its own. The shared provider-resolution API
traverses `requires_capabilities`, so transport verification rules can use
`payload_assessment` providers for payload presence/type, loading position,
secured-loading attestations and post-unloading carrier observations without
duplicating provider registrations. In the Husky examples,
`transport_position_visual_observation` remains a **visual candidate** for
position/emptiness, while `human_loading_and_handover` is a
`human_attestation` candidate for `payload_secured`. Visual evidence cannot
independently establish secure retention. A candidate provider does not imply
an accepted observation, physical delivery proof, or permission to move.

The capability vocabulary includes the moved check IDs under
`payload_assessment`; transport verification-rule check IDs remain supported
because a task rule specifies required outcomes, not provider ownership.
Transport-local `verification_support` is intentionally invalid under the
current capability schema. The examples use capability revision
`cap_cfg_12_inspection_sources` with matching Robot Profile artifact
references; they do not overwrite the previous revision.

## Declared power supply relationships

The optional `robot_profile.power_system.supply_connections` array associates
registered battery/external source IDs with declared functional subsystems.
For a **hypothetical** two-battery mobile manipulator:

```json
"supply_connections": [
  {"consumer_ref": {"kind": "subsystem", "id": "base"},
   "power_source_ids": ["base_battery"]},
  {"consumer_ref": {"kind": "subsystem", "id": "arm_01"},
   "power_source_ids": ["arm_battery"]}
]
```

The source IDs must exist in `power_system.battery_packs` or
`external_power_sources`; each consumer must be the profile's `base` or declared
`manipulator_id`. Duplicate IDs, unknown references and repeated consumer
mappings fail profile validation, including without a capabilities companion.
These rules also apply to the explicitly projected
`RobotStateProfileContext.supply_connections`. A dual-battery **illustration**
under `examples/robot_states/profile_contexts/` demonstrates the resulting
context, not verified wiring on a Husky.

These relationships are **declarations**, not live health evidence. They do not
represent redundant-feed logic, automatic switchover, power capacity,
installed wiring, or subsystem readiness. Omission means topology is unknown.
`RobotStateValidator` continues to check each reported source's identity,
status and timestamps; critical arm power does not by itself make the base
source critical. Task-specific power adequacy and stale or missing observations
remain runtime admission responsibilities and must fail closed when required.

## Spatial registration and map frame ownership (v3.19.0)

Semantic-zone schema `5.3-draft` requires `geometry_resource_ref` in **every**
zone, alongside `geometry_frame_id`. The common endpoint has `resource_type`
(`bim_model` or `environment_resource`), `resource_id`, `resource_revision`,
optional BIM `asset_id` or **required** map `asset_id`, and `frame_id`. The two
frame IDs on the zone must match. This is a breaking contract update; the old
frame-only zone format is not accepted and has no compatibility adapter.

`spatial_registration.schema.json` introduces one revisioned
`registration_id` with symmetric `source` / `target` endpoints and a precisely
directed `TARGET_FROM_SOURCE` translation/quaternion transform. Its
`verification.status`, metrics, method, timestamps and `evidence_refs` are
**untrusted declarations**, not authenticated verification. The structural
validator checks finite values, unit quaternion, identities/revisions and
cross-file map asset/frame references. It always returns an unresolved evidence
finding until a trusted deployment-specific assessor reviews independent
registration measurements, tolerance and provenance. The offline GUI/CLI never
mark a transform usable or publish ROS TF.

Example files intentionally use the synthetic frame `lab_f0_map`, not a global
literal `map`. The BIM source `bim_world` in the proposed registration is a
declared frame for `LAB_BIM` revision `LAB_BIM_REV_01`; the sample identity
transform is **not measured** and must not be used to navigate. The robot-state
localization `frame_id` and feedback `goal_error.error_frame_id` identify
coordinate systems, not map asset IDs. The environment resource/asset/revision
and map registration belong to task execution and local localization context.

Automatic cross-map transitions are **unsupported**: a transport task with
endpoints on different map assets receives
`TASK.CROSS_MAP_TRANSITION_UNSUPPORTED`. A shared frame name or spatial
registration does not make a cross-map route executable. Runtime authorization
still requires trusted map selection, registration evidence, TF freshness,
geometry coverage, robot footprint/clearance and local safety checks.

```bash
backbone-contract validate spatial_registration \
  src/transport_schema/examples/spatial_registrations/REG_LAB_BIM_TO_F0.example.json \
  --resources-dir src/transport_schema/examples/contract_bundle/environment_resources \
  --zones src/transport_schema/examples/semantic_zones/semantic_zones.json
backbone-contract validate semantic_zones src/transport_schema/examples/semantic_zones/semantic_zones.json \
  --resources-dir src/transport_schema/examples/contract_bundle/environment_resources \
  --registrations-dir src/transport_schema/examples/contract_bundle/spatial_registrations
```

A `REVIEW_REQUIRED` report is expected for registration evidence. See
`docs/SPATIAL_REGISTRATION.md` for input requirements and conservative behavior.

## Map-free robot state

Robot-state documents use schema `3.0`. An `OK` or `DEGRADED` localization report requires `frame_id`, full 3D `pose` and `observed_at`, **not** `map_ref`/`map_revision`. The schema rejects map identity in state. Navigation map selection and revision checks belong to task environment resources and localization algorithm / admission integration. Report `LOST`/`UNKNOWN` when a valid pose cannot be established; do not invent elevation, TF transforms or velocity. Absence of velocity does not verify a stopped robot.

`RobotStateProfileContext.from_profile(...)` remains an explicit validated projection, not a duplicate robot profile or a map registry. Optional power/attachment reports, controller state, and observation timestamps must follow the active schemas and context checks.

## Robot operational readiness and command preflight

Robot-state schema `3.0` retains **`STANDBY`**: a healthy, deliberately inactive robot
which is not immediately ready to accept an execution command. `READY` means the
robot reports general availability, **not** task-specific admission or a command
permission. Robot-state validation emits `STATE.READY_ALL_CONTROLLERS_DISABLED`
when `READY` is reported with every declared controller disabled; `STANDBY` with
reported motion is a semantic error. A manipulator need not be enabled when the
robot is ready only for mobile-base operation.

The existing `TaskCommandValidator.check(...)` performs read-only command
preflight against the **immutable task revision** and the latest optional
`robot_state` snapshot, in addition to its existing command identity, freshness,
duplicate detection and execution-lifecycle checks. `current_state` denotes the
**pre-command execution lifecycle** (including `READY`, `RUNNING`, `PAUSED` and transitional cancellation states); it is **not** the robot's
`operational_state`. Both must be supplied/checked independently.

| Action | Robot-state preflight | Effect of unresolved telemetry |
|---|---|---|
| `START` | Requires robot `READY`; navigation/transport require enabled, stopped base and usable localization | `REVIEW_REQUIRED`; definite faults/disabled base/ESTOP produce `REJECTED` |
| `RESUME` | Requires robot `PAUSED` and fresh, usable task-relevant controller/state | Same as START; no blind resumption |
| `PAUSE` | Checks consistency but **does not suppress** recovery on stale/unavailable robot telemetry | Warning; valid command still goes to executor review |
| `CANCEL` | Validates identities/lifecycle without requiring actuators to be enabled | Warning; executor must still coordinate safe cancellation |

The command checker always returns `dispatch_authorized: false` and
`runtime_command_issued: false`. Even `ELIGIBLE_FOR_EXECUTOR_REVIEW` is **not**
physical approval: snapshots imported from files are unauthenticated, and an
actual executor must recheck the authoritative live state, TF, localization,
controller and safety conditions before accepting an action. Command IDs and
stale or out-of-order requests must be deduplicated at the executing boundary.
A local e-stop remains independent of the command validator.

To inspect a JSON command with an offline robot state:

```bash
backbone-contract check-command src/transport_schema/examples/commands/start.example.json \
  --task src/transport_schema/examples/tasks/navigation.example.json \
  --execution-id exec_navigation_001 --current-state READY \
  --now 2026-10-29T17:00:10Z --max-age 60 \
  --robot-state path/to/current_robot_state.json --max-state-age 5
```

The robot-state snapshot must have matching timestamps and robot identity; the
packaged historical examples are *illustrations*, not fresh runtime telemetry.
The local GUI provides the same check under **Command preflight**, with explicit
selectors for the command, last robot state and execution lifecycle. It does
not offer a button to send physical robot commands.

## Validation configuration

The packaged offline validation settings are grouped by responsibility:

```text
validation_config/
├── checks/
│   └── robot_state.yaml           # Numeric tolerances and approved mathematical checks
└── companions/
    ├── task.yaml                  # Required related documents for a task
    ├── robot_profile.yaml         # Default profile companion requirements
    ├── robot_profile.cross_file.yaml  # Opt-in stricter profile requirements
    └── ...                        # Other contract-family companion settings
```

`RobotStateValidator` loads `checks/robot_state.yaml`;
`load_domain_validation_settings(...)` loads the corresponding file under
`companions/`. The `*.cross_file.yaml` variants remain explicitly selected
configurations rather than implicit defaults. An empty `required_companions`
list does not disable JSON Schema or local checks; a companion entry only
requests an already-implemented cross-file relationship. 
To supply a custom file, pass its actual path to the existing
`validation_config_path` / `--validation-config` argument as appropriate.
The old root-level YAML locations are no longer read. Neither category
authorizes robot execution or changes physical safety requirements.

## Execution lifecycle, feedback and IFC targets (v4.0.0)

Robot State 3.0 retains `operational_state` (`STANDBY`, `READY`, `EXECUTING`, `PAUSED`, `FAULT`, `ESTOP`, `UNKNOWN`) and adds optional `current_execution` with `task_id`, integer `task_revision`, `execution_id`, and `status` (`READY`, `STARTING`, `RUNNING`, `PAUSING`, `PAUSED`, `RESUMING`, `CANCELING`, `CANCELED`, `VERIFYING`, `COMPLETED`, `FAILED`). Omit the object when no execution has been accepted; omit `last_command` always. A matching `current_execution` with status `READY` confirms task acceptance, not execution authorization; a general robot `READY` does not. A rejected task leaves the robot snapshot unchanged and uses explicit Feedback `task_rejection`.

Feedback 3.0 adds three strictly typed `event_type` values to existing `stage`, `observation`, and `issue`: `command_ack` with `data.command_id`, `data.action`, `data.status` (`ACCEPTED`/`REJECTED`); `execution_state` with `data.status` (execution lifecycle enum), optionally `caused_by_command_id`; and `task_rejection` with `data.reason_code`. A rejected `command_ack` requires `reason_code`. Acknowledgments mean command admission, **not successful motion**. Stage state remains `RUNNING`, `STOPPED`, `COMPLETED`, `FAILED` and cannot prove task success or physical stationary state. Feedback preserves task/revision/run/robot/event IDs and timestamps. An optional monotonic `event_sequence` supports replay; actual idempotency, acknowledgments, timeouts, and safe transitions require robot-local runtime software.

The robot-local executor owns current_execution and transition events, including safe PAUSE, RESUME and CANCEL. `STARTING` can fail after START is accepted; report `FAILED`, not command REJECTED. `COMPLETED` is set only after the authoritative Backbone verification decision is received and reconciled, not merely when Nav2 reaches a goal. Until then report `VERIFYING`. `FAILED`/`CANCELED` are terminal outcomes, with physical state/faults still reported independently. An unknown verification outcome never becomes `COMPLETED`.

Task `targets[]` is an optional IFC-element array: optional `target_id` alias, required `element_ref {model_ref, revision_ref, global_id}`, optional `ifc_type`. This scopes IFC identity to an exact model revision; it is **not** a location goal, payload identity, or proof the IFC element exists. Without a model element resolver the static cross-file validator emits `TASK.IFC_TARGETS_UNRESOLVED` (UNKNOWN). Target aliases and IFC identity tuples must be unique. All position vectors in Robot State localization now use `x`, `y`, `z` in metres like task poses. Quaternion components remain `x/y/z/w` and velocity/error units retain their explicit suffixes. Old `x_m/y_m/z_m` position keys are rejected, not supported as aliases.

Example files: `examples/feedback/event.command_ack.start.example.json`, `event.execution.running.example.json`, `event.task_rejection.example.json`, `examples/robot_states/robot_state.husky_task_ready.example.json`, `examples/tasks/inspection.ifc_targets.example.json`. Demo workbench templates and the static site include the same concepts. This is an **offline contract extension**; no Kafka/ROS 2 executor or runtime verification reconciliation has been implemented here.

## Direct state-derived evidence (v3.18.0)

Robot State remains a continuous snapshot contract, while task Feedback reports
stage progress and intermediate observations. An execution-linked EvidenceRecord
can store a `pose` or `motion` observation directly with `captured_at`, task and
execution IDs, without a separate sampling document. The obsolete sampling
contract and its state-reference evidence event have been removed.
`evidence_record.schema.json` now requires `schema_version: "1.1"`; existing
`pose`, `motion`, `sensor_record`, `delivery_receipt`, `issue_resolution`,
`human_decision`, and `acquisition_interval` event types remain available.
These schema-valid records are not automatically trusted: ingestion must still
check capture provenance, timestamp freshness, frame consistency and
execution binding. This is a breaking API/schema change with no compatibility
wrapper or automatic migration.

## Validation boundaries

1. **Structural:** `SchemaValidator` / `SchemaRegistry` check types, format, required fields and strict schema versions.
2. **Cross-file:** domain validators resolve exact task, robot, resource, rule and policy references; incomplete inputs produce explicit findings rather than silent success.
3. **Runtime admission:** a separately deployed, authoritative checker must verify current robot configuration, pose/TF freshness, payload, retention, operating limits, map registration, zone permissions and local safety.
4. **Execution/evidence:** the executor owns motion and reports events; trusted ingestion binds immutable evidence and reviews to task revision, execution, robot, checkpoint and timestamps. `TaskOutcomeEvaluator` verifies completion without mistaking command acceptance for physical success.

`README.md` is the single entry-point guide. Project documentation is available under the repository `docs/` directory; obsolete release reports and historical fixtures are deliberately omitted from this distribution. This is a breaking contract release; producers must use the schema versions listed above rather than relying on implicit upgrades.


## Local web workbench (optional)

A minimal, offline GUI is under `gui/`. It uses the **same Python contract classes**
for structural and semantic validation, field resolution and task outcome evaluation.
It does not introduce a new Backbone service, database, middleware, ROS dependency,
or execution interface.

```bash
# From the repository root
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python gui/server.py --port 8766
# Open http://127.0.0.1:8766/ in a local browser
```

The **Connections** button beside the selected JSON opens a large dependency graph.
Alternatively, expand the collapsible **Contract Dependency Explorer** below the editor.
Click linked JSON cards to inspect the underlying JSON and explore incoming/outgoing
references. Filter contract dependencies separately from execution relationships.
Graph statuses distinguish exact matches, unversioned contextual links, missing,
ambiguous and external references. For supported **task** reference fields only,
choose another imported target and use **Preview → Validate → Apply** to update
in-browser JSON. A rejected source/target or unresolved identity cannot be applied.
Other references remain read-only; the graph never certifies execution or edits disk files.

1. Import JSON/YAML files or a ZIP, or click **Load demo** to load the curated
   `demo/` workspace: examples covering all 18 supported top-level document kinds,
   including navigation, transport, inspection and composite tasks. The fixed
   `demo/manifest.json` chooses which files load; see `demo/README.md`. If that
   folder is missing, the GUI creates `demo/_empty.json` as an invalid blank draft.
2. Use **New JSON** to copy a categorized example from the *same* `demo/` folder
   as an editable draft, rather than starting from `{}`. Task templates show
   navigation, transport, inspection and composite separately; reviews, evidence
   and resolution configuration live in **Advanced** or **Configuration**. Change
   the copied IDs and revisions before use. Edit using **raw JSON** or the
   **field editor** to change values, add/remove keys and array entries.
3. **Run field resolution** with STRICT, ASSISTED or FLEXIBLE mode. Imported
   resolution rule/selection documents are checked against the original allowed
   rule paths, modes, sources and actions. An output remains a candidate until
   explicitly applied in the editor.
4. **Run all checks** to see schema, local-domain and cross-file consistency reports.
   Feedback, commands and evidence with no matching task revision are reported.
   Task/policy connections are resolved by exact identifiers and revisions.
5. **Run command preflight** using a loaded command, its exact task revision, and the last imported robot-state snapshot. This is a non-authoritative warning/blocker preview, not dispatch.
6. **Evaluate task completion** by specifying the selected task, execution ID,
   start/evaluation timestamps and freshness limit. Stage feedback is matched to
   its task and execution. Unrelated records are rejected rather than silently
   ignored. Without external authenticated ingestion, evidence/review/receipts are
   **not trusted** and cannot establish a physical verified completion.
7. Use **Save JSON…** for a download, browser Save As, or a confirmed overwrite
   of a file previously selected for saving. You can also export the workspace.
   Browser edits do not automatically modify imported source files or registries.

The server binds only to `127.0.0.1` and serves only the static GUI and its
explicit API endpoints. It is meant for offline analysis, **not deployment on an
untrusted network**. ZIP and JSON input sizes are bounded, and the strict parser
rejects duplicate keys and nonfinite numbers. The GUI does not prove hardware
identity, authorize human reviews, resolve TF/map registration, or substitute for
live robot admission and safety checks.

For workbench regression tests: `python -m pytest -q gui/tests`.

## Resolution configuration layout

Resolution resources are grouped by contract, without changing the public Python API or
the JSON document formats:

```text
resolution/
├── policies/
│   ├── catalog.yaml
│   ├── strict.yaml
│   ├── assisted.yaml
│   ├── flexible.yaml
│   └── selections/           # Explicit per-field mode selections
├── contracts/
│   ├── robot_state/
│   │   ├── manifest.yaml    # Trusted rule-module selection and producer ownership
│   │   ├── defaults.yaml    # Reviewed non-observational defaults
│   │   └── rules/           # Per-field resolution rules
│   └── ...                 # Other registered/reserved contract families
└── sources/                # Approved provider configurations by contract
```

Pose and motion observations may be stored directly as execution-linked
`evidence_record` events. There is no separate robot-state sampling contract or
state-reference evidence event. Evidence provenance, freshness and execution binding
still require authoritative runtime validation. Empty defaults or sources catalogs
never grant permission to fabricate measurements. Reserved contract folders are not
executable until registered with an implemented Python validator. Use `examples/`
for example JSON instances and `validation_config/` for validation settings
(separate from resolution).


## Inspection data sources and processing results (v3.21.0)

Inspection capabilities declare named `data_sources`: `source_type: sensor` for raw
modalities (`rgb`, `depth`, `point_cloud`) and `source_type: processing` for a
sensor-backed method (for example, `vlm` or `object_detection`). Each processing
source declares its required `sensor_refs` and `input_types`, and its possible
`output_types`. The source ID is a logical contract reference, not a ROS service
name. Capabilities schema version `1.11` replaces the earlier sensor-only
`data_sources` format; there is no compatibility adapter. The example capability
revisions are updated consistently with their profile artifact references.

An inspection task may have explicit `acquisition.sensor_requests`,
`analysis_requests`, or both. Each processing request has a unique `request_id`,
`source_ref`, optional VLM `question`, and exact `verification_rule_id`.
All requests require a verification-policy target; a processing answer is not
proof of inspection correctness. The existing feedback event envelope is reused:
raw captures retain their individual `observed_at` timestamps and may declare an
`evidence_id`; processing reports carry `produced_at`,
`input_evidence_refs`, and multiple typed `outputs` (`string` payload or
`image` reference). Capture IDs in feedback are untrusted provenance claims.
Runtime ingestion must authenticate actual capture bytes, integrity, clock
synchronization and inference inputs independently.

`examples/feedback/inspection.two_sources.example.json` illustrates RGB+depth
inputs with different observation records and one VLM response. The local
feedback validator, outcome evaluator and GUI reject inconsistent source
identities, unsupported modalities/outputs and missing or temporally invalid
input links; they never promote an answer or a stage completion to physical
verification. The task and event envelopes and unrelated command contracts are
unchanged.

## Historical checkpoint replay and EvidenceRecord adaptation (v3.22.0)

`TaskOutcomeEvaluator.evaluate(...)` can reconstruct earlier checkpoint checks from
existing execution-linked Feedback and trusted observations. A completed stage
anchors its corresponding check window (`reporting.checkpoint_times`), rather
than treating loading observations as stale solely because the final assessment
occurs much later. `verification.checks[].evaluated_at` and gate
`requirements[].checkpoint_at` expose those times. Without a completed stage,
checks use the requested evaluation time and cannot independently establish
reported task completion. Stage completion is treated as the checkpoint boundary:
verification evidence captured **after** that boundary must be associated with
an appropriate later checkpoint or explicit later assessment; it is not
silently backdated to loading.

The API also accepts `evidence_records=[...]` and `evidence_bindings=[...]`.
Each explicit binding contains `event_id`, `phase`, `checkpoint`, `check_id`,
`provider_id`, and `method`. `EvidenceRecordAdapter` maps the *stored* measurements
of `pose`, `motion`, inspection sensor records, and destination receipts to the
existing normalized observation format. It never invents a provider or infers
payload securement from images, sensor file presence, or a human-decision label.
Payload-property checks continue to require suitable trusted normalized
observations. The binding **must be authenticated together with the record** by
an external ingestion service, which also supplies `trusted_evidence_ids` and
any authorized receipt/review actors. Neither IDs nor these JSON fields prove
that the source is trustworthy. Reusing one evidence ID ambiguously is rejected.

Historical acceptance is recomputed from the supplied immutable task revision,
rule documents, capability declarations, verification policy, event history,
review decisions, and authenticated evidence. `verification.rule_sha256`,
`verification.policy_sha256`, and `verification.capabilities_sha256` expose the
contract content used for the computation; retain these documents and digests
for reproducibility. This is **not** persistent storage of prior checkpoint
verdicts and does not prove that the same physical condition remains true.
New trusted retention failures are reported in `verification.later_findings` and
prevent a successful outcome; issue events remain independently visible.

Python entry point: `TaskOutcomeEvaluator.evaluate(task, feedback,
execution_id=..., started_at=..., evaluated_at=..., max_feedback_age_s=...,
observations=..., evidence_records=..., evidence_bindings=...,
trusted_evidence_ids=...)`. Standalone `VerificationGateEvaluator.evaluate`
also accepts `checkpoint_times={"loading:unit_id": "...RFC3339..."}` when an
**externally established** checkpoint boundary is available. The CLI provides
`evaluate-task --evidence-records ... --evidence-bindings ...`; the GUI accepts
EvidenceRecord and `evidence_binding` workspace entries, displays reconstructed
checkpoint times and later findings. **Both offline interfaces intentionally
supply empty trust sets and cannot establish verified physical completion.**

No new contract family, implicit source trust, compatibility wrapper, robot
command, or live runtime admission has been introduced.

`ContractCatalog(root).execution_history(task_id, task_revision, execution_id,
robot_id)` retrieves both event families for the exact run. Call
`TaskOutcomeEvaluator().evaluate_from_catalog(task, catalog, execution_id=...,
started_at=..., evaluated_at=..., max_feedback_age_s=...,
evidence_bindings=..., trusted_evidence_ids=...)` to use them directly.
The CLI equivalent is `evaluate-task ... --registry-root ROOT`; it cannot
attest imported records, even when the catalog itself is immutable.

## Crane subsystem and lifting contracts (offline examples)

The library now includes an optional `subsystems.crane` profile, `subsystems.cranes`
robot-state observations, and a dedicated `capability_profiles.lifting`. The crane
profile declares individual joint type, functional role, actuation, units and an
optional command interface. Passive joints cannot claim a command interface.

The `lifting` task defines the load unit, source and destination, lifting interface,
verification policy and exactly **one** motion target: `cartesian_load_pose`,
`cartesian_hook_pose`, `joint_position` or `joint_positions`. Revolute positions
use radians; prismatic positions use metres. **Joint trajectories, time-indexed
waypoints, actuator efforts and controller commands are not supported by the
lifting task.** Motion planning remains the responsibility of a separately
verified crane-local executor. Cartesian capability must not be declared until
its frame registration, conversion and local interface are verified.

The illustrative crane profile and lifting tasks are in `examples/robot_profiles/`,
`examples/capabilities/`, `examples/robot_states/`, `examples/tasks/`,
`examples/verification_rules/` and `examples/verification_policies/`. The demo
workbench exposes the same linked documents through `demo/manifest.json` and the
read-only sample registry. The website displays copies of the complete examples.

**Execution boundary:** lifting-capacity, load mass, rigging, swing and clearance
limits in these examples are UNKNOWN. Static validation may identify missing or
conflicting information but does not authorize a physical lift. The outcome
evaluator conservatively returns `REVIEW_REQUIRED` for lifting until a trusted
crane-specific physical-evidence evaluator is implemented. The ROS 2 adapter,
robot controller, original 250-case evaluation and five competency questions are
unchanged.
