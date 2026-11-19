"""
kafka_isaac_sim_bridge.py

Kafka ⇄ Isaac Sim bridge for one simulated robot. Messages: envelope 2.0
({header, payload, extension}, schemas/*.v2.schema.json in
kafka-ws-communication-pipeline), built and checked with envelope.py.

  in   agent.task      tasks with header.agentId == ROBOT_ID; taskType navigation
                       (params.goal {x, y, z, yaw?, frame: map}). Other task types
                       -> failed UNSUPPORTED_TASK_TYPE, invalid -> INVALID_TASK
  in   agent.command   ping -> agent.state; pause / resume hold and continue the
                       motion; stop -> running task failed STOPPED; cancel (taskId)
                       -> that task failed CANCELLED
  in   agent.safety    emergencyStop / protectiveStop -> robot stops, running task
                       failed SAFETY_STOP, new tasks refused until release
  out  agent.feedback  received, running (with progress every POSE_INTERVAL), then
                       completed / failed; header.causationId = the task's messageId
  out  agent.state     pose, availability and active task every POSE_INTERVAL
                       (shown live in the frontend's Construction site viewer)

Coordinates: goals arrive in the robot "map" frame (x/y ground plane, z up,
yaw in radians). The Isaac Sim world frame (z up, metres) is used as the map
frame 1:1. A navigation task drives the robot kinematically to the goal at
ROBOT_SPEED, facing the direction of travel, and applies goal.yaw on arrival.
A new task pre-empts the running one (failed PREEMPTED).

envelope.py (pure Python) is loaded from ../bridge (synced by sync_bridge.sh)
or from the directory of this script, so copy it along if you move the script.

Run this script from within the Isaac Sim Python environment:
    ./python.sh kafka_isaac_sim_bridge.py

Environment variables:
    HOST_ADDRESS      Kafka broker host                   (default: localhost)
    KAFKA_PORT        Kafka broker port                   (default: 19092)
    ROBOT_ID          agentId this bridge executes        (default: isaac-sim-robot)
                      — must match the robot_id in the agent registry
    AGENT_TYPE        header.agentType of the messages    (default: mobile_robot)
    ROBOT_PRIM        USD prim path of the robot          (default: /World/Robot)
    ROBOT_SPEED       navigation speed in m/s             (default: 0.5)
    POSE_INTERVAL     seconds between agent.state / progress messages (default: 1.0)
    ACCEPT_ALL_AGENTS "1" executes tasks for any agentId (debugging)
    KAFKA_GROUP_ID    consumer group                      (default: isaac_sim_<ROBOT_ID>)
    KAFKA_TOPIC_TASK, KAFKA_TOPIC_COMMAND, KAFKA_TOPIC_SAFETY, KAFKA_TOPIC_FEEDBACK,
    KAFKA_TOPIC_STATE topic names (defaults agent.task, agent.command, agent.safety,
                      agent.feedback, agent.state)
"""

import json
import math
import os
import queue
import sys
import threading
import time

from confluent_kafka import Consumer, Producer, KafkaError

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "bridge"), HERE]
try:
    import envelope as env  # noqa: E402
except ImportError:
    raise SystemExit("envelope.py not found: run ../sync_bridge.sh or copy envelope.py next to this script")

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

KAFKA_BROKER = f"{os.environ.get('HOST_ADDRESS', 'localhost')}:{os.environ.get('KAFKA_PORT', '19092')}"
KAFKA_TOPIC_TASK     = os.environ.get("KAFKA_TOPIC_TASK", env.TOPICS["task"])
KAFKA_TOPIC_COMMAND  = os.environ.get("KAFKA_TOPIC_COMMAND", env.TOPICS["command"])
KAFKA_TOPIC_SAFETY   = os.environ.get("KAFKA_TOPIC_SAFETY", env.TOPICS["safety"])
KAFKA_TOPIC_FEEDBACK = os.environ.get("KAFKA_TOPIC_FEEDBACK", env.TOPICS["feedback"])
KAFKA_TOPIC_STATE    = os.environ.get("KAFKA_TOPIC_STATE", env.TOPICS["state"])

ROBOT_ID          = os.environ.get("ROBOT_ID", "isaac-sim-robot")
AGENT_TYPE        = os.environ.get("AGENT_TYPE", "mobile_robot")
ROBOT_PRIM_PATH   = os.environ.get("ROBOT_PRIM", "/World/Robot")
ROBOT_SPEED_MPS   = float(os.environ.get("ROBOT_SPEED", "0.5"))
POSE_INTERVAL_S   = float(os.environ.get("POSE_INTERVAL", "1.0"))
ACCEPT_ALL_AGENTS = os.environ.get("ACCEPT_ALL_AGENTS") == "1"
# One group per robot: every simulated robot sees the whole topic and picks
# its own tasks.
KAFKA_GROUP_ID    = os.environ.get("KAFKA_GROUP_ID", f"isaac_sim_{ROBOT_ID}")

SOURCE = f"isaac_sim/{ROBOT_ID}"
SUPPORTED_TASK_TYPES = ("navigation",)
STOP_EVENTS = ("emergencyStop", "protectiveStop")
GOAL_TOLERANCE_M = 0.01

# ---------------------------------------------------------------------------
# Isaac Sim bootstrap (SimulationApp must exist before other omni imports)
# ---------------------------------------------------------------------------

from omni.isaac.kit import SimulationApp  # noqa: E402

simulation_app = SimulationApp({"headless": False})

import numpy as np  # noqa: E402
from omni.isaac.core import World  # noqa: E402
from omni.isaac.core.prims import XFormPrim  # noqa: E402
import omni.isaac.core.utils.prims as prim_utils  # noqa: E402

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def yaw_to_quat(yaw: float) -> np.ndarray:
    """Rotation about z as an Isaac (w, x, y, z) quaternion."""
    return np.array([math.cos(yaw / 2.0), 0.0, 0.0, math.sin(yaw / 2.0)])


def quat_to_yaw(q) -> float:
    w, x, y, z = (float(v) for v in q)
    return math.atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z))


def delivery_report(err, msg):
    if err is not None:
        print(f"[KAFKA] Delivery failed: {err}")


def addressed_to_us(message) -> bool:
    return ACCEPT_ALL_AGENTS or env.split(message)[0].get("agentId") == ROBOT_ID


# ---------------------------------------------------------------------------
# Bridge (all simulation access happens on the main thread in tick())
# ---------------------------------------------------------------------------


class IsaacBridge:
    def __init__(self, producer: Producer):
        self.producer = producer
        self.inbox: "queue.Queue[tuple]" = queue.Queue()  # (kind, message), kind: task | command | safety
        self.active = None  # {"meta": ..., "agentId": str, "start": np.ndarray, "goal": np.ndarray, "yaw": float|None}
        self.paused = False
        self.safety_stop = None  # the stop event while in a safety stop
        self.last_tick = time.monotonic()
        self.last_pose_pub = 0.0

        if prim_utils.is_prim_path_valid(ROBOT_PRIM_PATH):
            self.robot = XFormPrim(ROBOT_PRIM_PATH)
        else:
            self.robot = None
            print(f"[SIM] WARNING: robot prim '{ROBOT_PRIM_PATH}' not found - tasks will fail")

    # ---- Kafka output ----------------------------------------------------

    def _produce(self, topic: str, key: str, value: dict):
        self.producer.produce(
            topic,
            key=key.encode("utf-8"),
            value=json.dumps(value).encode("utf-8"),
            callback=delivery_report,
        )
        self.producer.poll(0)

    def current_pose(self):
        if self.robot is None:
            return None
        position, orientation = self.robot.get_world_pose()
        return {
            "x": float(position[0]),
            "y": float(position[1]),
            "z": float(position[2]),
            "yaw": quat_to_yaw(orientation),
            "frame": "map",
        }

    def availability(self) -> str:
        if self.safety_stop:
            return "safetyStop"
        if self.paused:
            return "paused"
        return "busy" if self.active else "available"

    def send_feedback(self, meta: dict, agent_id: str, status: str, message: str = "", progress=None,
                      error_code=None):
        feedback = env.feedback_message(meta, status, agent_id, SOURCE, agent_type=AGENT_TYPE,
                                        message=message, progress=progress, pose=self.current_pose(),
                                        error_code=error_code)
        self._produce(KAFKA_TOPIC_FEEDBACK, agent_id, feedback)
        print(f"[FEEDBACK] {meta['taskId']} -> {status}{f' ({message})' if message else ''}")

    def end_active(self, error_code: str, message: str):
        """Fail the running task (stop, cancel, safety stop, pre-emption) and stop moving."""
        if self.active:
            self.send_feedback(self.active["meta"], self.active["agentId"], "failed", message, error_code=error_code)
            self.active = None

    def publish_state(self, **header_kw):
        state = env.state_message(ROBOT_ID, SOURCE, pose=self.current_pose(), availability=self.availability(),
                                  active_task_id=self.active["meta"]["taskId"] if self.active else None,
                                  agent_type=AGENT_TYPE, **header_kw)
        self._produce(KAFKA_TOPIC_STATE, ROBOT_ID, state)

    # ---- Message handling (main thread) ------------------------------------

    def handle(self, kind: str, message: dict):
        {"task": self.handle_task, "command": self.handle_command, "safety": self.handle_safety}[kind](message)

    def handle_task(self, task: dict):
        meta = env.task_meta(task)
        agent_id = env.split(task)[0].get("agentId") or ROBOT_ID

        def fail(error_code, message):
            print(f"[TASK] {meta['taskId'] or '?'} rejected: {message}")
            if meta["taskId"]:
                self.send_feedback(meta, agent_id, "failed", message, error_code=error_code)

        error = env.check_task(task)
        if error:
            return fail("INVALID_TASK", f"Invalid task: {error}")
        params = task["payload"]["params"]
        if meta["taskType"] not in SUPPORTED_TASK_TYPES:
            return fail("UNSUPPORTED_TASK_TYPE",
                        f"taskType '{meta['taskType']}' is not supported by the Isaac Sim bridge "
                        f"(supported: {', '.join(SUPPORTED_TASK_TYPES)})")
        goal = params["goal"]
        if goal.get("frame", "map") != "map":
            return fail("INVALID_TASK", f"unsupported goal frame '{goal['frame']}' (expected 'map')")
        if self.safety_stop:
            return fail("SAFETY_STOP", f"robot is in a safety stop ({self.safety_stop})")
        if self.robot is None:
            return fail("NO_EXECUTOR", f"robot prim '{ROBOT_PRIM_PATH}' not found")

        self.send_feedback(meta, agent_id, "received")
        self.end_active("PREEMPTED", f"preempted by task {meta['taskId']}")
        position, _ = self.robot.get_world_pose()
        self.active = {
            "meta": meta,
            "agentId": agent_id,
            "start": np.array(position, dtype=float),
            "goal": np.array([float(goal["x"]), float(goal["y"]), float(goal["z"])]),
            "yaw": float(goal["yaw"]) if "yaw" in goal else None,
        }
        self.send_feedback(meta, agent_id, "running", "moving to goal", progress=0.0)

    def handle_command(self, message: dict):
        payload = message["payload"]
        command = payload["command"]
        print(f"[COMMAND] {command}")
        if command == "pause":
            self.paused = True
        elif command == "resume":
            self.paused = False
        elif command == "stop":
            self.paused = False
            self.end_active("STOPPED", payload.get("reason") or "stopped by operator")
        elif command == "cancel" and self.active and self.active["meta"]["taskId"] == payload.get("taskId"):
            self.end_active("CANCELLED", payload.get("reason") or "cancelled")
        self.publish_state(**env.reply_kwargs(message))

    def handle_safety(self, message: dict):
        header, payload, _ = env.split(message)
        event = payload["event"]
        print(f"[SAFETY] {event} from {header.get('source')}")
        if event in STOP_EVENTS:
            self.safety_stop = event
            self.end_active("SAFETY_STOP", f"{event}: {payload.get('reason') or header.get('source')}")
        elif event == "release":
            self.safety_stop = None
        self.publish_state(**env.reply_kwargs(message))

    # ---- Simulation ------------------------------------------------------

    def advance_motion(self, dt: float):
        """Move the active navigation task goal-wards by ROBOT_SPEED * dt."""
        if not self.active or self.paused:
            return
        position, orientation = self.robot.get_world_pose()
        position = np.array(position, dtype=float)
        goal = self.active["goal"]
        delta = goal - position
        distance = float(np.linalg.norm(delta))
        step = ROBOT_SPEED_MPS * dt

        if distance <= max(step, GOAL_TOLERANCE_M):
            final_yaw = self.active["yaw"]
            self.robot.set_world_pose(
                position=goal,
                orientation=yaw_to_quat(final_yaw) if final_yaw is not None else orientation,
            )
            self.send_feedback(self.active["meta"], self.active["agentId"], "completed", "goal reached", progress=1.0)
            self.active = None
            return

        heading = math.atan2(delta[1], delta[0])
        self.robot.set_world_pose(
            position=position + delta / distance * step,
            orientation=yaw_to_quat(heading),
        )

    def progress(self) -> float:
        total = float(np.linalg.norm(self.active["goal"] - self.active["start"]))
        if total <= GOAL_TOLERANCE_M:
            return 1.0
        position, _ = self.robot.get_world_pose()
        remaining = float(np.linalg.norm(self.active["goal"] - np.array(position, dtype=float)))
        return max(0.0, min(1.0, 1.0 - remaining / total))

    def tick(self):
        """Called once per simulation step from the main thread."""
        now = time.monotonic()
        dt = now - self.last_tick
        self.last_tick = now

        while True:
            try:
                self.handle(*self.inbox.get_nowait())
            except queue.Empty:
                break

        if self.robot is None:
            return
        self.advance_motion(dt)

        if now - self.last_pose_pub >= POSE_INTERVAL_S:
            self.last_pose_pub = now
            self.publish_state()
            if self.active and not self.paused:
                self.send_feedback(self.active["meta"], self.active["agentId"], "running", "moving to goal",
                                   progress=self.progress())


# ---------------------------------------------------------------------------
# Consumer thread (Kafka only — never touches the stage)
# ---------------------------------------------------------------------------


def classify(topic: str, message):
    """(kind, message) to queue for the main thread, or None if the message is not for us / invalid."""
    if not isinstance(message, dict) or not addressed_to_us(message):
        return None
    if topic == KAFKA_TOPIC_TASK:
        return "task", message  # checked in handle_task, so an invalid task still gets its failed feedback
    if topic == KAFKA_TOPIC_COMMAND:
        error = env.check_command(message)
        kind = "command"
    else:
        if env.split(message)[0].get("source") == SOURCE:
            return None  # our own report
        error = env.check_safety(message)
        kind = "safety"
    if error:
        print(f"[KAFKA] Skipped {kind}: {error}")
        return None
    return kind, message


def run_consumer(bridge: IsaacBridge, stop_event: threading.Event):
    consumer = Consumer({
        "bootstrap.servers": KAFKA_BROKER,
        "group.id": KAFKA_GROUP_ID,
        # Only new tasks: replaying old ones would move the robot.
        "auto.offset.reset": "latest",
        "enable.auto.commit": True,
    })
    topics = [KAFKA_TOPIC_TASK, KAFKA_TOPIC_COMMAND, KAFKA_TOPIC_SAFETY]
    consumer.subscribe(topics)
    print(f"[KAFKA] Consumer subscribed to {', '.join(topics)} (group {KAFKA_GROUP_ID})")

    try:
        while not stop_event.is_set():
            msg = consumer.poll(timeout=0.5)
            if msg is None:
                continue
            if msg.error():
                if msg.error().code() != KafkaError._PARTITION_EOF:
                    print(f"[KAFKA] Consumer error: {msg.error()}")
                continue

            try:
                raw = json.loads(msg.value().decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                print(f"[KAFKA] Invalid JSON: {exc}")
                continue

            item = classify(msg.topic(), raw)
            if item is None:
                continue
            header = env.split(raw)[0]
            print(f"[KAFKA] {item[0]} {header.get('messageId')} on {msg.topic()}")
            bridge.inbox.put(item)
    finally:
        consumer.close()
        print("[KAFKA] Consumer closed")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main():
    world = World(stage_units_in_meters=1.0)
    world.scene.add_default_ground_plane()
    world.reset()

    producer = Producer({
        "bootstrap.servers": KAFKA_BROKER,
        "client.id": f"isaac-sim-{ROBOT_ID}",
        "acks": "all",
        "enable.idempotence": True,
        "retries": 10,
        "linger.ms": 10,
    })

    bridge = IsaacBridge(producer)
    stop_event = threading.Event()
    consumer_thread = threading.Thread(
        target=run_consumer,
        args=(bridge, stop_event),
        daemon=True,
        name="kafka-consumer",
    )
    consumer_thread.start()

    print(f"[BRIDGE] Kafka <-> Isaac Sim bridge running. Broker: {KAFKA_BROKER}")
    print(f"[BRIDGE]   robot      : {ROBOT_ID} @ {ROBOT_PRIM_PATH} ({ROBOT_SPEED_MPS} m/s)")
    print(f"[BRIDGE]   consuming  : {KAFKA_TOPIC_TASK}, {KAFKA_TOPIC_COMMAND}, {KAFKA_TOPIC_SAFETY}")
    print(f"[BRIDGE]   publishing : {KAFKA_TOPIC_FEEDBACK}, {KAFKA_TOPIC_STATE}")

    try:
        while simulation_app.is_running():
            world.step(render=True)
            bridge.tick()
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        consumer_thread.join(timeout=3)
        producer.flush(5)
        simulation_app.close()
        print("[BRIDGE] Shutdown complete")


if __name__ == "__main__":
    main()
