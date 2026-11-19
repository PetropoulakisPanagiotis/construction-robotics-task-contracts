"""Kafka <-> ROS 2 bridge for the lab crane.

The shared bridge (bridge/kafka_ros2_bridge.py + bridge/agent_core.py, synced from
kafka-ws-communication-pipeline with ../sync_bridge.sh) with the crane's defaults:

  agent.task --(agentId == crane-01, transport)--> /kafka_crane_commands
                                                 (flat task JSON, std_msgs/String)
  agent.task --(agentId == crane-01, navigation)--> /labcrane/navigation/goal_pose (PoseStamped)
  agent.command pause / resume / stop / cancel --> /kafka_crane_commands ({command, taskId?} JSON)
  agent.safety --> /labcrane/kafka_safety (JSON)
  /labcrane/feedback (JSON {taskId, status, ...}) --> agent.feedback
  /labcrane/joint_states (sensor_msgs/JointState) --> agent.state (jointState)
  Benchmark tasks (extension.eval.benchmark) are acknowledged without reaching the controller.

The former Lift + Release are one transport task (params.load, pickup, dropoff); the
former Hold is the pause command. The crane controller must read the flat task JSON
{taskId, taskType, messageId, correlationId, agentId, target, params} and the command JSON.

No pose in agent.state: the crane's base stands still; the viewer places it from the fleet
(mount yaw 90 deg: the lab frame is base_base_link turned +90 deg) and moves its joints.
Goals arrive in the lab frame and are converted back (MAP_TRANSFORM_YAW_DEG=90). Set POSE_SOURCE=topic (+ POSE_TOPIC) to publish a pose anyway.

All defaults can be overridden in the environment, e.g.
  HOST_ADDRESS=10.152.49.150 KAFKA_PORT=19093 python3 kafka_ros2_bridge-crane.py
  ROS_FEEDBACK_TOPIC=/robot_feedback ROS_ROBOT_IDS=crane1,crane-01 python3 kafka_ros2_bridge-crane.py
Options: see bridge/kafka_ros2_bridge.py and bridge/agent_core.py.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "bridge"))
from launch import run  # noqa: E402

DEFAULTS = {
    "ROBOT_ID": "crane-01",
    "ROBOT_LABEL": "crane",
    "ROBOT_NAMESPACE": "/labcrane",
    "DEFAULT_PROJECT_ID": "10",
    "AGENT_TYPE": "crane_robot",
    "JSON_TASK_TYPES": "transport",
    "CONTROL_COMMANDS": "pause,resume,stop,cancel",
    "ROS_COMMAND_TOPIC": "/kafka_crane_commands",
    "GOAL_POSE_TASK_TYPES": "navigation",
    "POSE_SOURCE": "off",
    "JOINT_STATE_SOURCE": "topic",
    "CAMERA_SOURCE": "off",
    "VLM_SOURCE": "topic",
    # The lab frame ("map" on Kafka) is the crane's base_base_link turned +90 deg about z
    # (lab x = crane -y, the jib at slewing 0; EXPERIMENTS.md, Section 1). Goals and the
    # transport's pickup / dropoff are converted into the controller's frame (base_base_link,
    # sent as frame_id ROBOT_MAP_FRAME). The joint states need no conversion.
    "MAP_TRANSFORM_ENABLED": "1",
    "MAP_TRANSFORM_X_M": "0.0",
    "MAP_TRANSFORM_Y_M": "0.0",
    "MAP_TRANSFORM_YAW_DEG": "90.0",
    "ROBOT_MAP_FRAME": "map",
}

if __name__ == "__main__":
    run(DEFAULTS)
