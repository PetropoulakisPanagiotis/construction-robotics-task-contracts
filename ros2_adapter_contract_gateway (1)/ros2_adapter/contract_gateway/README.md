# Optional contract-aware gateway (Husky first)

This extension uses the existing `bridge/` Kafka/ROS 2 adapter. It does **not**
copy or change `backbone_contracts` schemas or API. The existing crane, camera,
VLM, safety and feedback paths continue unchanged. With `CONTRACT_CONFIG`
unset, the adapter behaves exactly as before.

## Dependency and setup

Use the exact revision of `construction-robotics-task-contracts` that matches
this integration (RobotState 2.12 / Navigation Task 1.8). Install `PyYAML`,
`jsonschema`, and `referencing` in the gateway's Python environment if missing.
Do not put a second schema copy in this repository. If the contracts package
is not installed as a distribution, add the directory containing both
`backbone_contracts/` and `schema/` to `PYTHONPATH`:

```bash
export PYTHONPATH="/path/to/contracts/src/transport_schema:$PWD:${PYTHONPATH:-}"
export CONTRACT_CONFIG="$PWD/config/husky_contracts.yaml"
python3 huskey/kafka_ros2_bridge-huskey.py
```

Run from the inner `ros2_adapter-panos/` directory. The Husky launcher still
owns existing broker, ROS domain, MinIO and map-transform settings. The crane
launcher does not load contract gateway unless explicitly configured.

## Modes

`pipelines.robot_state.mode`:
- `off`: existing Kafka path only
- `shadow` (default): validate a snapshot locally; Kafka stays unchanged
- `contract`: registered `RobotStateService.accept()`; publish the accepted
  contract under `extension.ibrc.contract` with standard `agent.state` fields

Contract mode requires `registry_root` and the **exact registered** profile
revision in the config. Unknown localization status has **no contract pose**.
No source is automatically assumed healthy from receiving Odometry. `battery`
and `localization_health` are optional and disabled. Configured battery
`power_id` must match the real registered profile.

`pipelines.navigation_task.mode`:
- `off`: unchanged legacy dispatch
- `shadow` (default): compare a complete Task in the extension against legacy
  Kafka task fields; warn if absent/mismatched; existing dispatch unchanged
- `enforce`: requires a separately verified runtime admission callback injected
  into the gateway; the current launcher does **not** provide one, so enabling
  this mode fails closed during startup. Missing references, TF and local robot
  readiness cannot be established from a Task JSON alone. Never claim that
  passing `Task.from_dict()` authorizes navigation.

The incoming task extension format is:

```json
{
  "schemaRef": "ext.ibrc.navigation_task.v1",
  "ibrc": {"contractType": "navigation_task", "contract": {}}
}
```

The state extension uses `ext.ibrc.robot_state.v1` and `contractType=robot_state`.
These are **proposed identifiers**; register an actual extension schema and
consumer interpretation with the Kafka/Backbone owner before production.
`target.globalId` in legacy `agent.task` must be supplied explicitly; it is
**not** inferred from `goal_zone_ref`. The `contract_goal_frame` config is an
explicit identity/alias agreement for comparing goal coordinates; it does not
calibrate or validate the existing map transform. Physical admission is a
separate check.

The shared bridge has two small opt-in hooks in `bridge/agent_core.py` and
`bridge/kafka_ros2_bridge.py`. `bridge/` is upstream-synced: port these hooks
to the upstream `kafka-ws-communication-pipeline` before the next sync or they
will be overwritten.

## Tests without Kafka, ROS 2 or MinIO

```bash
python3 -m contract_gateway.cli --config config/husky_contracts.yaml status
python3 -m contract_gateway.cli --config config/husky_contracts.yaml state-preview
python3 -m contract_gateway.cli --config config/husky_contracts.yaml \
  task-preview --contract /path/to/contracts/src/transport_schema/examples/tasks/navigation.example.json \
  --target-global-id TEST_NAV_TARGET
python3 -m pytest -q tests/test_contract_gateway.py
```

The previews are synthetic, unregistered and never authorize actuation.
For a real Kafka broker, save a complete preview envelope to JSON and call:

```bash
python3 -m contract_gateway.cli --config config/husky_contracts.yaml \
  kafka-publish --json /path/to/preview.json --broker localhost:19092 \
  --topic ibrc.test.agent.state
```

For test-only ROS, use `ros-publish --topic /ibrc_test/odom` and configure a
separate gateway to subscribe to that test topic. The command refuses normal
Husky topics. Avoid connecting a test domain or task topic to a physical
navigation controller.

## Missing data and persistence

Raw ROS data is held in a small last-value buffer. `UNKNOWN`/omission represent
unavailable contract fields; arbitrary nulls or empty strings are never used.
Only **accepted** RobotState snapshots are stored by the existing
`RobotStateService` in its registered runtime storage. Task definitions belong
in the authoritative Backbone revisioned task repository; Kafka carries them
but does not store them as contracts automatically. The Backbone receiver
must separately validate/store them.

`agent.feedback`, `agent.command`, `agent.safety`, `sensor.data`, `sensor.input`,
crane paths and legacy transport are intentionally unchanged. `legacy_routes`
reports these passthrough paths; it does not override the existing bridge. They do not
produce contract-backed evidence unless a subsequent integration is enabled.
