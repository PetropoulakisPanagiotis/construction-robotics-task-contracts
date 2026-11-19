# ros2_adapter
## ROS2-Kafka Bridge - CRANE Example 
adapter for kafka to listen and convert topics - ros-kafka-bridge
The ROS2-Kafka Bridge is a crucial component that enables communication between the ROS2 ecosystem and the Kafka messaging system. This bridge allows for seamless integration of ROS2-based robotic applications with Kafka, facilitating real-time data exchange and command execution.


## Setup Instructions

1. Create a folder `FOR5672` and navigate into it.
2. Clone the following repositories in this folder `FOR5672`:
   - `deployments`:
   - `project-management`:
   - `frontend`:
   - `frontend-service`:
   - `instruction-manager`:
   - `ros2_adapter`:
3. Ensure Docker Desktop is running with Docker Compose v2 enabled.
4. Navigate into the `deployments` folder directory.
   - Create an .env file in the folder and copy the contents of `.env`.
   - Create the external Docker network `ibrc_net` if it doesn't exist
     ```bash
     docker network create ibrc_net
     ```
   - Build and run the Kafka cluster:
     ```bash
     docker compose -f docker-compose.kafka.yaml up --build -d
     ```
   - Build and run the SQL cluster:
     ```bash
     docker compose -f docker-compose.sql.yaml up --build -d
     ```
   - Build and run the IBRC microservices:
     ```bash
     docker compose -f docker-compose.ibrc.yaml up --build -d
     ```
   - Load the caddyfile:
     ```bash
     docker exec -it gateway caddy reload --config /etc/caddy/Caddyfile
     ```
5. Navigate into the `project-management` directory and build the project-management-api container:

    Create an .env file in the folder and copy the contents of `.env`.

    ```bash
    docker compose -f docker-compose.project-management.yaml up --build -d
    ```

6. Navigate into the `instruction-manager` directory and build the instruction container:

    Create an .env file in the folder and copy the contents of `.env`.

    ```bash
    docker compose -f docker-compose.instruction-manager.yaml up --build -d
    ```

10. Verify that all containers are running:

    ```bash
    docker ps
    ```

## ROS 2 robot bridges (`crane/`, `huskey/`)

One process per robot. Both wrappers start the **shared bridge** in `bridge/`
(`kafka_ros2_bridge.py` + `agent_core.py` + `envelope.py` + `protocol.py`). The source of truth is
`kafka-ws-communication-pipeline/ros2-bridge`; `./sync_bridge.sh` copies it here and writes
`bridge/VERSION`, which every bridge prints on start. Run the sync after every change
in the pipeline repo, and don't edit `bridge/*.py` here.

```bash
./sync_bridge.sh                                   # ../kafka-ws-communication-pipeline by default
HOST_ADDRESS=10.152.49.150 KAFKA_PORT=19093 python3 crane/kafka_ros2_bridge-crane.py
HOST_ADDRESS=10.152.49.150 KAFKA_PORT=19094 python3 huskey/kafka_ros2_bridge-huskey.py
ROBOT_ID=bench-03 HOST_ADDRESS=10.152.49.150 python3 bridge/agent_core.py   # extra benchmark consumer (A3), no ROS
```

| | Crane (`crane-01`) | Husky (`husky-01`) |
| --- | --- | --- |
| task `transport` (former `Lift` + `Release`) | flat task JSON -> `/kafka_crane_commands` | `failed` (`UNSUPPORTED_TASK_TYPE`) |
| task `navigation` (former `MoveTo`) | `PoseStamped` -> `/labcrane/navigation/goal_pose` | `PoseStamped` -> `/a200_1044/navigation/goal_pose` |
| `agent.command` `pause` / `resume` (former `Hold`), `stop`, `cancel` | JSON -> `/kafka_crane_commands` | ignored (no control) |
| `agent.command` `ping` | answered with `agent.state` | answered with `agent.state` |
| `agent.safety` | JSON -> `/labcrane/kafka_safety`, new tasks refused while stopped | JSON -> `/a200_1044/kafka_safety`, same |
| controller feedback | `/labcrane/feedback` | `/husky_feedback` |
| `agent.state` pose | off (base stands still) | `/a200_1044/amcl_pose` |
| `agent.state` jointState | `/labcrane/joint_states` | off |

Every default is an environment variable and can be overridden (see the docstrings of the
wrappers, `bridge/kafka_ros2_bridge.py` and `bridge/agent_core.py`). Check the crane's
`ROS_COMMAND_TOPIC`, `ROS_FEEDBACK_TOPIC` and `ROS_ROBOT_IDS` against the controller.

**Evaluation contract** (the same code for the crane, the Husky and the simulated agents):

- Messages use the 2.0 envelope `{header, payload, extension}` (schemas in
  `kafka-ws-communication-pipeline/schemas/`). Only tasks with `header.agentId == ROBOT_ID`.
  Own consumer group `ros2_bridge_<ROBOT_ID>`.
- `received` immediately. Then the controller's `running` / `completed` / `failed` with
  `executionDurationMs` and `errorCode`, linked to the task (`header.causationId` = the task's
  `messageId`, `correlationId` copied).
- `extension.eval.benchmark` -> `received` + `completed` without reaching the controller
  (scenarios A and C). The preflight is a `ping` on `agent.command`, answered with `agent.state`.
- The `eval` block is copied into every feedback's `extension.eval` (plus consume time,
  partition/offset, clock offset). `eval-*` Kafka headers go on every message. The clock is synchronised against
  `http://HOST_ADDRESS:8080/eval/clock`.
- **Offset commit after `received`** (`COMMIT_MODE=received`). The task's offset is
  committed once the broker has confirmed its `received` feedback. After a disconnect or a
  restart, the bridge resumes from there and Kafka replays what it missed.
- **Deduplication by `messageId`.** A replayed task is answered with `received` +
  `duplicate: true` and not executed again. The handled ids are kept in
  `~/.ibrc_bridge/seen_<ROBOT_ID>.txt` (`STATE_DIR`), so this also holds across restarts.
- **Stale tasks.** A task whose `expiresAt` has passed is answered with `failed` /
  `EXPIRED` and not executed.

`ROBOT_ID` must equal the agent id in the Agent Registry / project fleet, otherwise the viewer
shows a "not in project" agent. Note: the Husky default changed from `huskey-01` to `husky-01`
(the id the evaluation scenarios use). Don't run two bridges for the same robot.

The old single-file bridges (`robot_kafka_bridge.py`, Isaac Sim, ...) are in `legacy/`.

## Isaac Sim bridge (`legacy/kafka_isaac_sim_bridge.py`)

Executes tasks for **one** simulated robot in Isaac Sim and reports back. Messages use the 2.0 envelope
`{header, payload, extension}` (`schemas/*.v2.schema.json` in `kafka-ws-communication-pipeline`), built with
`envelope.py`, which the bridge loads from `../bridge` (kept current by `./sync_bridge.sh`) or from its own
directory — copy it along if you move the script.

| Direction | Topic | Content |
| --- | --- | --- |
| in | `agent.task` | Only tasks whose `header.agentId` equals `ROBOT_ID`. Task type `navigation` (`params.goal` in the map frame, optional `yaw`). Other task types -> `failed` / `UNSUPPORTED_TASK_TYPE`, invalid tasks -> `failed` / `INVALID_TASK`. |
| in | `agent.command` | `ping` -> `agent.state`; `pause` / `resume` hold and continue the motion; `stop` -> running task `failed` / `STOPPED`; `cancel` (with `taskId`) -> that task `failed` / `CANCELLED`. |
| in | `agent.safety` | `emergencyStop` / `protectiveStop` -> the robot stops, the running task `failed` / `SAFETY_STOP`, new tasks are refused until `release`. |
| out | `agent.feedback` | `received`, `running` (with `progress` every `POSE_INTERVAL`), then `completed` / `failed`. `header.causationId` is the task's `messageId`, `correlationId` is copied, so the frontend's task analyser links it exactly. |
| out | `agent.state` | `{pose: {x, y, z, yaw, frame: "map"}, availability, activeTaskId}` every `POSE_INTERVAL`, and as the answer to a command or safety event — shown live in the Construction site viewer. |

A navigation task drives the robot kinematically (`set_world_pose`) at `ROBOT_SPEED` towards the goal,
facing the direction of travel, and applies `goal.yaw` on arrival. A new task pre-empts the running one
(`failed` / `PREEMPTED`). The Isaac Sim world frame is used 1:1 as the robot map frame (z up, metres). All
stage access happens on the main simulation loop; the Kafka consumer thread only queues messages. Old
tasks are not replayed (`auto.offset.reset = latest`). The v1.1 commands `SetJoint` and the legacy
`{type: "move_to", robotId, ...}` format are no longer accepted.

```bash
# inside the Isaac Sim Python environment
ROBOT_ID=husky-01 ROBOT_PRIM=/World/Husky HOST_ADDRESS=<backbone host> ./python.sh kafka_isaac_sim_bridge.py
```

| Variable | Default | Purpose |
| --- | --- | --- |
| `ROBOT_ID` | `isaac-sim-robot` | agentId this bridge executes — use the robot's `robot_id` from the agent registry so it can be selected in the viewer |
| `AGENT_TYPE` | `mobile_robot` | `header.agentType` of the bridge's messages |
| `ROBOT_PRIM` | `/World/Robot` | USD prim path of the robot |
| `ROBOT_SPEED` | `0.5` | navigation speed (m/s) |
| `POSE_INTERVAL` | `1.0` | seconds between state / progress messages |
| `HOST_ADDRESS`, `KAFKA_PORT` | `localhost`, `19092` | Kafka OUTSIDE listener |
| `KAFKA_GROUP_ID` | `isaac_sim_<ROBOT_ID>` | consumer group (one per robot) |
| `KAFKA_TOPIC_TASK`, `_COMMAND`, `_SAFETY`, `_FEEDBACK`, `_STATE` | `agent.task`, `agent.command`, `agent.safety`, `agent.feedback`, `agent.state` | topic names |
| `ACCEPT_ALL_AGENTS` | — | `1` executes tasks for any agentId (debugging) |

## Optional contract gateway (Husky)

An opt-in `contract_gateway/` package supports shadow RobotState v2.12
assembly from MOLA Odometry and validation of complete Navigation Task v1.8
extensions. The existing bridge and crane behavior are unchanged by default:
set `CONTRACT_CONFIG` to a YAML file to enable the mapping layer.

See [contract_gateway/README.md](contract_gateway/README.md) for
contract API dependency setup, `config/husky_contracts.yaml`, registered-state
persistence, strict admission limitations and offline/Kafka/ROS test CLI examples.
The JSON Schema source stays in the independently versioned `backbone_contracts`
package; no schema definitions are duplicated here.
