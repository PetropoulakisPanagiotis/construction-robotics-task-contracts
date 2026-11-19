"""
kafka_isaac_sim_bridge.py

Kafka → Isaac Sim bridge.

Consumes robot instruction messages from the Kafka topic `agent.instruction`,
applies them to an Isaac Sim simulation via the omni.isaac.core Python API,
and publishes simulation state (pose + task status) back to `agent.feedback`.

Run this script from within the Isaac Sim Python environment:
    ./python.sh kafka_isaac_sim_bridge.py

Environment variables:
    HOST_ADDRESS   Kafka broker host  (default: localhost)
    KAFKA_PORT     Kafka broker port  (default: 19092)
    ROBOT_PRIM     USD prim path of the robot in the stage
                   (default: /World/Robot)
"""

import json
import os
import time
import threading

from confluent_kafka import Consumer, Producer, KafkaError

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

KAFKA_BROKER = f"{os.environ.get('HOST_ADDRESS', 'localhost')}:{os.environ.get('KAFKA_PORT', '19092')}"
KAFKA_TOPIC_COMMAND  = "agent.instruction"
KAFKA_TOPIC_FEEDBACK = "agent.feedback"
KAFKA_GROUP_ID       = "isaac_sim_group"

ROBOT_PRIM_PATH = os.environ.get("ROBOT_PRIM", "/World/Robot")

# How often (seconds) the background thread publishes simulation state
FEEDBACK_INTERVAL_S = 1.0

# ---------------------------------------------------------------------------
# Isaac Sim bootstrap
# ---------------------------------------------------------------------------

from omni.isaac.kit import SimulationApp  # noqa: E402  (must come after env setup)

simulation_app = SimulationApp({"headless": False})

import omni.kit.commands  # noqa: E402
from omni.isaac.core import World  # noqa: E402
from omni.isaac.core.utils.nucleus import get_assets_root_path  # noqa: E402
import omni.isaac.core.utils.prims as prim_utils  # noqa: E402
from pxr import Gf  # noqa: E402

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def delivery_report(err, msg):
    if err is not None:
        print(f"[KAFKA] Delivery failed: {err}")
    else:
        print(f"[KAFKA] Sent to '{msg.topic()}' [partition {msg.partition()}] offset {msg.offset()}")


def get_robot_pose(world: World) -> dict:
    """Return the current world-frame translation of the robot prim."""
    try:
        prim = world.stage.GetPrimAtPath(ROBOT_PRIM_PATH)
        if not prim.IsValid():
            return {}
        xform = omni.usd.get_world_transform_matrix(prim)
        translation = xform.ExtractTranslation()
        return {"x": translation[0], "y": translation[1], "z": translation[2]}
    except Exception as exc:
        print(f"[POSE] Could not read robot pose: {exc}")
        return {}


def apply_instruction(world: World, payload: dict):
    """
    Translate a robot.instruction payload into a simulation action.

    Supported instruction types
    ---------------------------
    move_to   : {"type": "move_to", "x": float, "y": float, "z": float}
    set_joint : {"type": "set_joint", "joint": str, "position": float}
    stop      : {"type": "stop"}
    """
    instruction_type = payload.get("type", "unknown")

    if instruction_type == "move_to":
        target = Gf.Vec3d(
            float(payload.get("x", 0.0)),
            float(payload.get("y", 0.0)),
            float(payload.get("z", 0.0)),
        )
        prim_utils.set_prim_attribute_value(
            ROBOT_PRIM_PATH,
            "xformOp:translate",
            target,
        )
        print(f"[SIM] move_to applied: {target}")

    elif instruction_type == "set_joint":
        joint_name = payload.get("joint")
        joint_pos  = float(payload.get("position", 0.0))
        joint_prim_path = f"{ROBOT_PRIM_PATH}/{joint_name}"
        prim_utils.set_prim_attribute_value(
            joint_prim_path,
            "drive:angular:physics:targetPosition",
            joint_pos,
        )
        print(f"[SIM] set_joint '{joint_name}' → {joint_pos}")

    elif instruction_type == "stop":
        # Apply zero velocity — implementation depends on your robot model
        print("[SIM] stop instruction received")

    else:
        print(f"[SIM] Unknown instruction type: '{instruction_type}' — ignored")


# ---------------------------------------------------------------------------
# Consumer thread
# ---------------------------------------------------------------------------


def run_consumer(world: World, producer: Producer, stop_event: threading.Event):
    consumer = Consumer({
        "bootstrap.servers": KAFKA_BROKER,
        "group.id": KAFKA_GROUP_ID,
        "auto.offset.reset": "earliest",
        "enable.auto.commit": True,
    })
    consumer.subscribe([KAFKA_TOPIC_COMMAND])
    print(f"[KAFKA] Consumer subscribed to '{KAFKA_TOPIC_COMMAND}'")

    try:
        while not stop_event.is_set():
            msg = consumer.poll(timeout=0.5)
            if msg is None:
                continue
            if msg.error():
                if msg.error().code() != KafkaError._PARTITION_EOF:
                    print(f"[KAFKA] Consumer error: {msg.error()}")
                continue

            raw = msg.value().decode("utf-8")
            print(f"[KAFKA] Received: {raw}")

            try:
                payload = json.loads(raw)
            except json.JSONDecodeError as exc:
                print(f"[KAFKA] Invalid JSON: {exc}")
                continue

            required_fields = ["taskId", "robotId", "type"]
            missing = [f for f in required_fields if f not in payload]
            if missing:
                print(f"[KAFKA] Message missing required fields {missing} — skipped")
                continue

            # Apply the instruction inside the simulation
            apply_instruction(world, payload)

            # Acknowledge via feedback topic
            feedback = {
                "taskId":  payload["taskId"],
                "robotId": payload["robotId"],
                "guuid":   payload.get("guuid", ""),
                "status":  "running",
                "source":  "isaac_sim",
                "pose":    get_robot_pose(world),
            }
            producer.produce(
                KAFKA_TOPIC_FEEDBACK,
                json.dumps(feedback).encode("utf-8"),
                callback=delivery_report,
            )
            producer.poll(0)

    finally:
        consumer.close()
        print("[KAFKA] Consumer closed")


# ---------------------------------------------------------------------------
# Periodic state publisher thread
# ---------------------------------------------------------------------------


def run_state_publisher(world: World, producer: Producer, stop_event: threading.Event):
    """Publish simulation pose at a regular interval regardless of instructions."""
    while not stop_event.is_set():
        pose = get_robot_pose(world)
        if pose:
            state = {
                "taskId":  "state_update",
                "robotId": os.environ.get("ROBOT_ID", "isaac-sim-robot"),
                "guuid":   "",
                "status":  "idle",
                "source":  "isaac_sim",
                "pose":    pose,
            }
            producer.produce(
                KAFKA_TOPIC_FEEDBACK,
                json.dumps(state).encode("utf-8"),
                callback=delivery_report,
            )
            producer.poll(0)
        time.sleep(FEEDBACK_INTERVAL_S)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


def main():
    world = World(stage_units_in_meters=1.0)
    world.scene.add_default_ground_plane()
    world.reset()

    producer = Producer({
        "bootstrap.servers": KAFKA_BROKER,
        "client.id": "isaac-sim-producer",
        "acks": "all",
        "enable.idempotence": True,
        "retries": 10,
        "linger.ms": 10,
    })

    stop_event = threading.Event()

    consumer_thread = threading.Thread(
        target=run_consumer,
        args=(world, producer, stop_event),
        daemon=True,
        name="kafka-consumer",
    )
    publisher_thread = threading.Thread(
        target=run_state_publisher,
        args=(world, producer, stop_event),
        daemon=True,
        name="state-publisher",
    )

    consumer_thread.start()
    publisher_thread.start()

    print(f"[BRIDGE] Kafka ↔ Isaac Sim bridge running. Broker: {KAFKA_BROKER}")
    print(f"[BRIDGE]   consuming  : {KAFKA_TOPIC_COMMAND}")
    print(f"[BRIDGE]   publishing : {KAFKA_TOPIC_FEEDBACK}")
    print(f"[BRIDGE]   robot prim : {ROBOT_PRIM_PATH}")

    try:
        while simulation_app.is_running():
            world.step(render=True)
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        consumer_thread.join(timeout=3)
        publisher_thread.join(timeout=3)
        producer.flush()
        simulation_app.close()
        print("[BRIDGE] Shutdown complete")


if __name__ == "__main__":
    main()
