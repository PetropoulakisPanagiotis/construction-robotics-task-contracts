"""Kafka <-> ROS 2 bridge for the Clearpath Husky (MOLA lidar odometry + navigation_controller).

The shared bridge (bridge/kafka_ros2_bridge.py + bridge/agent_core.py, synced from
kafka-ws-communication-pipeline with ../sync_bridge.sh) with the Husky's defaults:

  agent.task --(agentId == huskey-01, navigation)--> /a200_1044/navigation/goal_pose (PoseStamped),
      goal converted from the lab frame (crane base, "map" on Kafka) into the MOLA map
  /a200_1044/navigation_controller/state (String: TRACKING*, GOAL_REACHED, ...) --> agent.feedback
      (running / completed / failed of the last goal; a new goal preempts the previous one)
  /husky_feedback (JSON {taskId, status, ...}) --> agent.feedback (manual / other controllers)
  /a200_1044/mola/lidar_odometry/pose --> agent.state (pose converted into the lab frame)

  Lab <-> MOLA registration uses X=0.81 m, Y=2.72 m, yaw=0 degrees copied from the
  previous Husky startup script. IMPORTANT: the old transform was outgoing-pose-only;
  this bridge applies it in both directions. Verify calibration before navigation.
  See kafka-ws-communication-pipeline/EXPERIMENTS.md, Section 7.
  VLM results with images (hsky_vlm_engine, as in the former Husky bridge): VLM_RESULT_SOURCE=topic.
  agent.safety --> /a200_1044/kafka_safety (JSON); agent.command ping --> agent.state
  camera -> MinIO + sensor.data (sensor image-huskey-sensor-1)
  sensor.input inspection tasks --> /a200_1044/vlm_question, answers --> sensor.data
  Benchmark tasks (extension.eval.benchmark) are acknowledged without reaching Nav2.

This deployment uses ROBOT_ID=huskey-01 from the previous Husky startup script.
The colleague's evaluation scenarios and tasks.json use husky-01. Both sides must
use the same ID; override ROBOT_ID or update the Agent Registry accordingly.

All defaults can be overridden in the environment, e.g.
  HOST_ADDRESS=10.152.49.150 KAFKA_PORT=19094 python3 kafka_ros2_bridge-huskey.py
Options: see bridge/kafka_ros2_bridge.py and bridge/agent_core.py.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bridge"))
from launch import run  # noqa: E402

DEFAULTS = {
    # Robot identity: preserved from your previous Husky startup
    "ROBOT_ID": "husky-01",
    # Backbone connection
    "HOST_ADDRESS": "10.181.195.170",
    "KAFKA_BROKER": "10.181.195.170:19094",
    # ROS 2 network (set before kafka_ros2_bridge is imported)
    "ROS_DOMAIN_ID": "49",
    "RMW_IMPLEMENTATION": "rmw_cyclonedds_cpp",
    # Your colleague's original Husky-specific defaults
    "ROBOT_LABEL": "husky",
    "ROBOT_NAMESPACE": "/a200_1044",
    "ROS_FEEDBACK_TOPIC": "/husky_feedback",
    "DEFAULT_PROJECT_ID": "10",
    "AGENT_TYPE": "mobile_robot",
    "EXTENSION_SCHEMA_REF": "ext.mobile_robot.husky_a200.v1",
    "GOAL_POSE_TASK_TYPES": "navigation",
    "POSE_SOURCE": "topic",
    "POSE_TOPIC": "/a200_1044/mola/lidar_odometry/pose",
    "POSE_MSG_TYPE": "odometry",
    # New adapter replaces old POSE_TRANSFORM_* with MAP_TRANSFORM_*
    "MAP_TRANSFORM_ENABLED": "1",
    "POSE_MAP_FRAME": "map",
    # WARNING: copied from old outgoing-pose transform; validate for bidirectional use
    "MAP_TRANSFORM_X_M": "0.81",
    "MAP_TRANSFORM_Y_M": "2.72",
    "MAP_TRANSFORM_Z_M": "0.0",
    "MAP_TRANSFORM_YAW_DEG": "0",
    "FEEDBACK_SOURCE": "controller_state",
    # Continuous camera upload off; VLM result snapshots still enabled
    "CAMERA_SOURCE": "off",
    "SENSOR_ID": "image-huskey-sensor-1",
    # MinIO / sensor.data
    "MINIO_ENDPOINT": "10.181.194.131:9000",
    "MINIO_BUCKET": "sensor-data",
    "MINIO_ROBOT_USER": "ibrc-robot",
    # Sensitive! Do not commit this file. Prefer injecting this through the environment.
    "MINIO_ROBOT_PASSWORD": "TVqQ79CPUJQxG3OIXHwSvUKYD3ZmT6s0",
    # Question input + image result processing
    "VLM_SOURCE": "topic",
    "VLM_RESULT_SOURCE": "topic",
    "VLM_RESULT_TOPIC": "/hsky_vlm_camera/result",
}


if __name__ == "__main__":
    # Same behavior as `unset MINIO_ACCESS_KEY MINIO_SECRET_KEY` in your Bash script:
    # avoid stale generic MinIO credentials overriding this robot account.
    os.environ.pop("MINIO_ACCESS_KEY", None)
    os.environ.pop("MINIO_SECRET_KEY", None)
    run(DEFAULTS)
