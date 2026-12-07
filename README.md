# Backbone Information Contracts

Revisioned information contracts, offline validation, information resolution, and evidence-based task outcome assessment for the Information Backbone for Robotic Construction (IBRC). The library does not command robots or replace robot-local safety.

## Companion paper

**Modular Information Contracts for Robotic Construction Tasks**

Panagiotis Petropoulakis, Tamira Wrabel, Mohammad Reza Kolani, Sebastian Esser, Suhyung Jang, André Borrmann, and Alois Knoll

Authors 1–6: School of Engineering and Design and Georg Nemetschek Institute, Technical University of Munich, Germany. Alois Knoll: School of Computation, Information and Technology, Technical University of Munich, Germany.

[Documentation website](docs/index.html) · [Hosted workbench](https://construction-robotics-workbench.onrender.com/) · [Repository](https://github.com/PetropoulakisPanagiotis/construction-robotics-task-contracts/)

![Architecture of the contract-based extension to the IBRC](docs/assets/architecture-framework.png)

## Repository structure

```text
.
├── docs/                   # Published documentation site and examples
├── scripts/                # Supporting visualization utilities
├── gui/                    # Local browser workbench and its tests
├── src/
│   └── transport_schema/  # Contracts package, schemas, fixtures, experiments, tests
├── pyproject.toml          # Package and pytest configuration
├── .gitignore
└── README.md
```

The Python import name is `backbone_contracts`. Contract schemas, examples, demo fixtures, local registry, resolution settings, test suite, and offline experimental evaluation remain together under `src/transport_schema/`.

## Execution lifecycle

Robot State includes optional `current_execution` (task ID/revision/run/status) without command history. Feedback carries `command_ack` (ACCEPTED/REJECTED linked to `command_id`), `execution_state` transitions, `task_rejection`, plus existing stage/observation/issue reports. Verified `COMPLETED` requires independent Backbone verification reconciliation. Task `targets[]` references IFC elements within an exact model/revision. Localization positions use `x/y/z` in metres, not `x_m/y_m/z_m`. See [the contract library guide](src/transport_schema/README.md) and the [site examples](docs/index.html). Breaking migration details are in `BACKBONE_RELEASE_INSTRUCTIONS.txt`.

## Installation

From the repository root (Python 3.10+):

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[test]'
# Run the offline tests without auto-loading ROS 2 pytest plugins:
bash scripts/test_contracts.sh -q
```

## Optional ROS 2 environment dependencies

If the virtual environment can see ROS 2 Humble packages and `pip check` reports missing
`jinja2` or `typeguard` for `generate-parameter-library-py`, install the optional helpers:

```bash
python -m pip install -e '.[ros-env]'
python -m pip check
```

The `ros-env` extra installs Jinja2, typeguard, and lark. They are not dependencies of
the standalone contract library. For the offline Backbone test suite, use
`scripts/test_contracts.sh` to prevent automatic loading of unrelated ROS 2 pytest
plugins. This is not a command for running ROS launch/integration tests.

## Command-line validation

```bash
backbone-contract --help
backbone-contract validate robot_state \
  src/transport_schema/examples/robot_states/robot_state.husky_fixed.json
```

## Browser workbench (local or optional hosted demo)

```bash
python gui/server.py --port 8766
```

For a local offline revision registry use `python gui/server.py --port 8766 --registry-root ~/backbone_registry`. The GUI keeps registry revisions separate from drafts and sample contracts; hosted mode exposes only the read-only sample catalog.

Open `http://127.0.0.1:8766/` in the local browser. By default, the GUI binds only to localhost. For optional Render deployment using the same Python APIs and frontend, see [GUI hosting instructions](gui/RENDER_DEPLOYMENT.md). The public demo is offline/read-only with respect to robot execution and is not a runtime safety or evidence-trust authority. Its example documents are read from `src/transport_schema/demo/`.

## Offline experiments

```bash
python -m experimental_evaluation.run --experiment all --strict
bash scripts/test_contracts.sh -q gui/tests src/transport_schema/experimental_evaluation/test_offline.py
```

The frozen E1--E4 cases are under `src/transport_schema/experimental_evaluation/offline/`; evaluation reports are written to its `results/offline/` directory.

For detailed contract semantics, safety limitations, and data examples, see [the contract library guide](src/transport_schema/README.md) and the [offline evaluation guide](src/transport_schema/experimental_evaluation/README.md). The [documentation website](docs/index.html) is independent of the local GUI.

## Crane subsystem and lifting contracts (offline examples)

The library includes an optional `subsystems.crane` profile, `subsystems.cranes`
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
crane-specific physical-evidence evaluator is implemented. The paper’s 250 offline cases and five competency questions are separate from physical robot experiments.

## Acknowledgments

We gratefully acknowledge the support of the German Research Foundation (DFG) for funding the project under grant FOR 5672, subproject A “Generic framework for simulating and executing robotized construction”, grant number 517965147. Furthermore, we would like to thank the Georg Nemetschek Institute for its support of this research.

## Cite

```bibtex

```
