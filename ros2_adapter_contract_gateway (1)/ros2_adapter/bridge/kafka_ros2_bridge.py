"""Kafka <-> ROS 2 bridge for one robot (ROS 2 Humble, rclpy). Messages: envelope 2.0.

  agent.task --(agentId == ROBOT_ID, GOAL_POSE_TASK_TYPES)--> ROS_GOAL_TOPIC (geometry_msgs/PoseStamped)
  agent.task --(agentId == ROBOT_ID, JSON_TASK_TYPES)--> ROS_COMMAND_TOPIC (flat task JSON, std_msgs/String)
  agent.command --(CONTROL_COMMANDS)--> ROS_COMMAND_TOPIC ({command, taskId?, reason?} JSON)
  agent.command ping --> agent.state (answered by the bridge itself)
  agent.safety --> ROS_SAFETY_TOPIC ({event, reason?, zone?, pose?} JSON); while stopped,
                   new tasks are refused (agent_core.py)
  ROS_FEEDBACK_TOPIC (JSON std_msgs/String) --> agent.feedback
  POSE_TOPIC + JOINT_STATE_TOPIC --(when changed, else as heartbeat)--> agent.state
  CAMERA_TOPIC --(every CAMERA_INTERVAL s, JPEG)--> MinIO <bucket>/<SENSOR_ID>/latest.jpg
                                                  + sensor.data (image reading)
  sensor.input --(inspection task for ROBOT_ID)--> ROS_QUESTION_TOPIC (question text, std_msgs/String)
  ROS_ANSWER_TOPIC (std_msgs/String) --> sensor.data (text reading, causationId = the task)
                                         + agent.feedback completed (result.readingId)

A navigation task becomes a PoseStamped: params.goal x/y/z -> pose.position, goal.yaw
(rad) -> pose.orientation quaternion, goal.frame (default map) -> header.frame_id.
JSON_TASK_TYPES (e.g. the crane's transport) are forwarded as one flat JSON object
(protocol.flat_task: {taskId, taskType, messageId, correlationId, agentId, target?,
params, extension?}). Other task types are answered with failed / UNSUPPORTED_TASK_TYPE.

The Kafka side (filtering, received ack, benchmark handling, eval block and
headers, clock sync, messageId deduplication, offset commit after `received`,
expiresAt, commands, safety stop) is agent_core.py, shared with ros2_adapter/ and
the simulated agents; its settings (COMMIT_MODE, STATE_DIR, EVAL_CLOCK_URL,
AGENT_TYPE, EXTENSION_SCHEMA_REF, ...) are documented there.

The robot controller only needs to publish {taskId, status} (optionally progress,
message, pose, errorCode, result, extension) as JSON on ROS_FEEDBACK_TOPIC; the bridge
fills in the rest from the task it forwarded (causationId, correlationId, taskType, target, ...).

The robot's VLM node answers on ROS_ANSWER_TOPIC with either plain text or JSON
{"answer": "...", "question": "..."}; the answer is linked to the last question forwarded.

Message builders: envelope.py, protocol.py. Schemas: ../schemas/.

Configuration (environment; examples in config/*.env):
  ROBOT_ID            REQUIRED, agentId this bridge serves (e.g. husky-01)
  ROBOT_NAMESPACE     REQUIRED, the robot's ROS namespace <ns> (prefix of the default topics).
                      No default on purpose: a wrong default sends goals to another robot.
  ROBOT_LABEL         name in logs and the `source` field, default "robot" (e.g. husky, crane)
  KAFKA_BROKER        bootstrap servers host:port. Alternatively HOST_ADDRESS + KAFKA_PORT
  KAFKA_PORT          default 19092 (host/VPN); 19093 for LAN, 19094 for WiFi clients
  KAFKA_GROUP_ID      consumer group, default ros2_bridge_<ROBOT_ID>
  KAFKA_OFFSET_RESET  latest (default: no replay of old tasks) | earliest
  GOAL_POSE_TASK_TYPES comma list of task types sent as PoseStamped goal, default navigation
  JSON_TASK_TYPES     comma list of task types forwarded as flat JSON, default none
                      (crane: transport)
  CONTROL_COMMANDS    comma list of agent.command commands forwarded as JSON to
                      ROS_COMMAND_TOPIC, default none (crane: pause,resume,stop,cancel)
  ROS_GOAL_TOPIC      default <ns>/navigation/goal_pose
  ROS_COMMAND_TOPIC   topic of the JSON tasks and commands, default <ns>/kafka_commands
  ROS_SAFETY_TOPIC    default <ns>/kafka_safety
  ROS_FEEDBACK_TOPIC  default <ns>/feedback
  ROS_ROBOT_IDS       comma list of robot ids in ROS feedback that belong to this
                      robot, default ROBOT_ID
  ACK_ON_RECEIVE      1 (default) publish a `received` feedback for every task
  DEFAULT_PROJECT_ID  projectId used in feedback when the task has none, default none
  COMMIT_MODE, STATE_DIR, DEDUP_SIZE, EVAL_CLOCK_URL, AGENT_TYPE, EXTENSION_SCHEMA_REF: see agent_core.py

  State (agent.state: pose, joint values, availability, active task):
  POSE_SOURCE         topic (default) | off
  POSE_TOPIC          default <ns>/amcl_pose
  POSE_MSG_TYPE       pose_with_covariance (default, AMCL) | pose_stamped | odometry
  POSE_MAP_FRAME      expected frame of POSE_TOPIC, default map (warns on any other frame);
                      with MAP_TRANSFORM_ENABLED the frame name of the shared lab frame instead
  POSE_INTERVAL       seconds between pose checks, default 0.5. Unchanged poses
                      are only re-sent every POSE_HEARTBEAT seconds (default 5).

  Fixed map registration (robots that localise in their own map, e.g. the Husky's MOLA map,
  while tasks and agent.state use the shared lab frame; EXPERIMENTS.md, Section 1):
  MAP_TRANSFORM_ENABLED 1 to convert; 0 (default) passes goals and poses unchanged
  ROBOT_MAP_FRAME     header.frame_id of the robot's map (POSE_TOPIC frame, goal frame_id).
                      Empty: learned from the first pose and pinned; a later change of the
                      frame stops the pose output and goals fail until restart.
  MAP_TRANSFORM_X_M, MAP_TRANSFORM_Y_M, MAP_TRANSFORM_Z_M, MAP_TRANSFORM_YAW_DEG
                      T_lab_robot, the robot map's origin in the lab frame:
                      p_lab = Rz(yaw) p_robot + t. Goals (PoseStamped) are converted
                      lab -> robot map, poses robot map -> lab (frame POSE_MAP_FRAME).
                      Flat JSON tasks (JSON_TASK_TYPES): every point in params / target
                      ({x, y, ...}, e.g. pickup / dropoff) is converted lab -> robot frame.

  Controller state strings (controllers without {taskId, status} feedback):
  FEEDBACK_SOURCE     json (default): ROS_FEEDBACK_TOPIC only. controller_state: additionally
                      ROS_CONTROLLER_STATE_TOPIC (std_msgs/String) for the PoseStamped goals:
                      TRACKING* -> running, GOAL_REACHED -> completed, FAILED/ERROR/ABORTED/
                      REJECTED -> failed (protocol.controller_state_status). The string has no
                      task id, so it belongs to the last goal; a new goal preempts the previous
                      one (failed / PREEMPTED), as in the simulation.
  ROS_CONTROLLER_STATE_TOPIC default <ns>/navigation_controller/state
  REQUIRE_TRACKING_FOR_COMPLETION 1 (default): GOAL_REACHED completes a goal only after a
                      TRACKING* state of that goal (the previous goal's arrival is ignored)
  JOINT_STATE_SOURCE  topic | off (default), e.g. the crane's slewing/trolley/hook
  JOINT_STATE_TOPIC   default <ns>/joint_states (sensor_msgs/JointState)
  JOINT_NAMES         comma list of joints to forward, default all
  JOINT_STATE_INTERVAL seconds between joint checks, default 0.1. Unchanged states are only
                      re-sent every JOINT_STATE_HEARTBEAT seconds (default 5).
  Every agent.state carries the latest pose and joint values together.

  Camera (MinIO + sensor.data). Needs `pip install minio opencv-python` and cv_bridge
  for raw images; with CAMERA_SOURCE=off none of these are imported.
  CAMERA_SOURCE       topic (default) | off
  SENSOR_ID           required while CAMERA_SOURCE=topic, e.g. camera-husky-01
  CAMERA_TOPIC        default <ns>/sensors/camera_0/color/image
  CAMERA_MSG_TYPE     image (default, sensor_msgs/Image) | compressed (sensor_msgs/CompressedImage,
                      uploaded as is, no cv_bridge needed)
  CAMERA_INTERVAL     seconds between uploads, default 1.0 (only the newest frame is sent)
  CAMERA_JPEG_QUALITY 0-100, default 80
  MINIO_ENDPOINT      host:port, default HOST_ADDRESS:9000
  MINIO_ACCESS_KEY    the robots' write-only account (MINIO_ROBOT_USER in the backbone .env)
  MINIO_SECRET_KEY    (MINIO_ROBOT_PASSWORD); never the root credentials
  MINIO_BUCKET        default sensor-data
  SENSOR_OBJECT_KEY   default <SENSOR_ID>/latest.jpg (overwritten on every upload)

  Inspection tasks (VLM questions):
  VLM_SOURCE          topic (default) | off
  ROS_QUESTION_TOPIC  default <ns>/vlm_question
  ROS_ANSWER_TOPIC    default <ns>/vlm_answer
  VLM_SENSOR_ID       sensorId of the answer readings, default SENSOR_ID or vlm-<ROBOT_ID>
  VLM_RESULT_SOURCE   off (default) | topic: VLM results with the inspected image
                      (hsky_vlm_interfaces/VlmResult {result_id, prompt, answer, image}) ->
                      JPEG in MinIO <bucket>/<VLM_SENSOR_ID>/vlm/<result_id>.jpg + sensor.data
                      image reading with the answer as description (and the last inspection
                      task's completed feedback). Needs minio, cv_bridge, opencv.
  VLM_RESULT_TOPIC    default /hsky_vlm_camera/result

  Kafka topic names: KAFKA_TOPIC_TASK (agent.task), KAFKA_TOPIC_FEEDBACK (agent.feedback),
  KAFKA_TOPIC_STATE (agent.state), KAFKA_TOPIC_COMMAND (agent.command), KAFKA_TOPIC_SAFETY
  (agent.safety), KAFKA_TOPIC_SENSOR (sensor.data), KAFKA_TOPIC_QUESTION (sensor.input).
"""
import io
import json
import math
import os
import queue
import threading
import time
import uuid

import rclpy
import rclpy.node
from geometry_msgs.msg import PoseStamped, PoseWithCovarianceStamped
from nav_msgs.msg import Odometry
from rclpy.qos import QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import CompressedImage, Image, JointState
from std_msgs.msg import String

import envelope
import protocol
from agent_core import AgentCore, ClockSync, CoreConfig


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


ROBOT_ID = env("ROBOT_ID")
if not ROBOT_ID:
    raise SystemExit("Set ROBOT_ID to the agentId this bridge serves (e.g. ROBOT_ID=husky-01)")
ROBOT_NAMESPACE = "/" + env("ROBOT_NAMESPACE").strip("/")
if ROBOT_NAMESPACE == "/":
    raise SystemExit("Set ROBOT_NAMESPACE to the robot's ROS namespace (e.g. ROBOT_NAMESPACE=/a200_1044)")
ROBOT_LABEL = env("ROBOT_LABEL", "robot")
SOURCE = f"ros2_bridge/{ROBOT_LABEL}"

# The broker address depends on the network the robot is in, so there is no default.
HOST_ADDRESS = env("HOST_ADDRESS")
KAFKA_BROKER = env("KAFKA_BROKER") or (
    f"{HOST_ADDRESS}:{env('KAFKA_PORT', '19092')}" if HOST_ADDRESS else "")
if not KAFKA_BROKER:
    raise SystemExit("Set KAFKA_BROKER (host:port) or HOST_ADDRESS (+ KAFKA_PORT)")
KAFKA_TOPIC_SENSOR = env("KAFKA_TOPIC_SENSOR", "sensor.data")
KAFKA_TOPIC_QUESTION = env("KAFKA_TOPIC_QUESTION", "sensor.input")


def env_list(name: str, default: str = "") -> tuple:
    return tuple(s.strip() for s in env(name, default).split(",") if s.strip())


GOAL_POSE_TASK_TYPES = env_list("GOAL_POSE_TASK_TYPES", "navigation")
JSON_TASK_TYPES = env_list("JSON_TASK_TYPES")
CONTROL_COMMANDS = env_list("CONTROL_COMMANDS")
ROS_GOAL_TOPIC = env("ROS_GOAL_TOPIC") or f"{ROBOT_NAMESPACE}/navigation/goal_pose"
ROS_COMMAND_TOPIC = env("ROS_COMMAND_TOPIC") or f"{ROBOT_NAMESPACE}/kafka_commands"
ROS_SAFETY_TOPIC = env("ROS_SAFETY_TOPIC") or f"{ROBOT_NAMESPACE}/kafka_safety"
ROS_FEEDBACK_TOPIC = env("ROS_FEEDBACK_TOPIC") or f"{ROBOT_NAMESPACE}/feedback"

POSE_SOURCE = env("POSE_SOURCE", "topic").lower()
POSE_TOPIC = env("POSE_TOPIC") or f"{ROBOT_NAMESPACE}/amcl_pose"
POSE_MSG_TYPE = env("POSE_MSG_TYPE", "pose_with_covariance").lower()
POSE_MAP_FRAME = env("POSE_MAP_FRAME", "map")
POSE_INTERVAL = float(env("POSE_INTERVAL", "0.5"))
POSE_HEARTBEAT = float(env("POSE_HEARTBEAT", "5"))

JOINT_STATE_SOURCE = env("JOINT_STATE_SOURCE", "off").lower()
JOINT_STATE_TOPIC = env("JOINT_STATE_TOPIC") or f"{ROBOT_NAMESPACE}/joint_states"
JOINT_NAMES = env_list("JOINT_NAMES")
JOINT_STATE_INTERVAL = float(env("JOINT_STATE_INTERVAL", "0.1"))
JOINT_STATE_HEARTBEAT = float(env("JOINT_STATE_HEARTBEAT", "5"))

CAMERA_SOURCE = env("CAMERA_SOURCE", "topic").lower()
SENSOR_ID = env("SENSOR_ID")
CAMERA_TOPIC = env("CAMERA_TOPIC") or f"{ROBOT_NAMESPACE}/sensors/camera_0/color/image"
CAMERA_MSG_TYPE = env("CAMERA_MSG_TYPE", "image").lower()
CAMERA_INTERVAL = float(env("CAMERA_INTERVAL", "1.0"))
CAMERA_JPEG_QUALITY = int(env("CAMERA_JPEG_QUALITY", "80"))
MINIO_ENDPOINT = (env("MINIO_ENDPOINT") or (f"{HOST_ADDRESS}:9000" if HOST_ADDRESS else ""))
MINIO_ENDPOINT = MINIO_ENDPOINT.split("://", 1)[-1].rstrip("/")  # Minio() wants host:port, no scheme
MINIO_ACCESS_KEY = env("MINIO_ACCESS_KEY")
MINIO_SECRET_KEY = env("MINIO_SECRET_KEY")
MINIO_BUCKET = env("MINIO_BUCKET", "sensor-data")
SENSOR_OBJECT_KEY = env("SENSOR_OBJECT_KEY") or f"{SENSOR_ID}/latest.jpg"

VLM_SOURCE = env("VLM_SOURCE", "topic").lower()
ROS_QUESTION_TOPIC = env("ROS_QUESTION_TOPIC") or f"{ROBOT_NAMESPACE}/vlm_question"
ROS_ANSWER_TOPIC = env("ROS_ANSWER_TOPIC") or f"{ROBOT_NAMESPACE}/vlm_answer"
VLM_SENSOR_ID = env("VLM_SENSOR_ID") or SENSOR_ID or f"vlm-{ROBOT_ID}"
VLM_RESULT_SOURCE = env("VLM_RESULT_SOURCE", "off").lower()
VLM_RESULT_TOPIC = env("VLM_RESULT_TOPIC") or "/hsky_vlm_camera/result"

MAP_TRANSFORM_ENABLED = env("MAP_TRANSFORM_ENABLED", "0") == "1"
ROBOT_MAP_FRAME = env("ROBOT_MAP_FRAME").lstrip("/")
MAP_TRANSFORM = protocol.MapTransform.from_degrees(
    float(env("MAP_TRANSFORM_X_M", "0")), float(env("MAP_TRANSFORM_Y_M", "0")),
    float(env("MAP_TRANSFORM_Z_M", "0")), float(env("MAP_TRANSFORM_YAW_DEG", "0")))

FEEDBACK_SOURCE = env("FEEDBACK_SOURCE", "json").lower()
if FEEDBACK_SOURCE not in ("json", "controller_state"):
    raise SystemExit("FEEDBACK_SOURCE must be json or controller_state")
ROS_CONTROLLER_STATE_TOPIC = (env("ROS_CONTROLLER_STATE_TOPIC")
                              or f"{ROBOT_NAMESPACE}/navigation_controller/state")
REQUIRE_TRACKING_FOR_COMPLETION = env("REQUIRE_TRACKING_FOR_COMPLETION", "1") == "1"


def task_to_pose_stamped(task: dict, stamp, transform=None, robot_frame=None) -> PoseStamped:
    """Navigation task (validated) -> geometry_msgs/PoseStamped in the goal frame, or, with
    `transform` (protocol.MapTransform), converted from the lab frame into the robot's map
    `robot_frame`."""
    goal = task["payload"]["params"]["goal"]
    goal = {"x": float(goal["x"]), "y": float(goal["y"]), "z": float(goal["z"]),
            "yaw": float(goal.get("yaw") or 0.0), "frame": goal.get("frame") or "map"}
    if transform is not None:
        goal = {**transform.to_robot(goal), "frame": robot_frame}
    msg = PoseStamped()
    msg.header.stamp = stamp
    msg.header.frame_id = goal["frame"]
    msg.pose.position.x = goal["x"]
    msg.pose.position.y = goal["y"]
    msg.pose.position.z = goal["z"]
    (msg.pose.orientation.x, msg.pose.orientation.y,
     msg.pose.orientation.z, msg.pose.orientation.w) = protocol.yaw_to_quaternion(goal["yaw"])
    return msg


class KafkaRos2Bridge(rclpy.node.Node):
    def __init__(self):
        super().__init__(f"kafka_bridge_{ROBOT_ID.replace('-', '_')}")
        self.lock = threading.Lock()
        self.running = True
        self.last_question = None  # {question, sensorId, task} of the last inspection forwarded

        log = self.get_logger().info
        self.clock = ClockSync.from_env(HOST_ADDRESS)
        if self.clock:
            self.clock.start(log)
        cfg = CoreConfig.from_env(ROBOT_ID, KAFKA_BROKER, SOURCE, label=ROBOT_LABEL,
                                  supported_task_types=GOAL_POSE_TASK_TYPES + JSON_TASK_TYPES)
        # Kafka is polled in the core's own thread, so the ROS executor is never
        # blocked by consumer.poll().
        self.core = AgentCore(cfg, execute=self.execute, log=log, clock=self.clock,
                              control=self.control if CONTROL_COMMANDS else None, on_safety=self.on_safety)
        self.producer = self.core.producer
        self.consumer = self.core.consumer
        self.in_flight = self.core.in_flight

        self.contract_gateway = None
        contract_config = env("CONTRACT_CONFIG")
        if contract_config:
            # Imported only when configured; the original adapter needs no contract dependencies.
            import sys
            sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            from contract_gateway.runtime import ContractGateway
            self.contract_gateway = ContractGateway(
                contract_config, agent_id=ROBOT_ID, pose_topic=POSE_TOPIC,
                pose_msg_type=POSE_MSG_TYPE, log=log)
            self.core.preflight_task = self.contract_gateway.preflight_task

        self.goal_publisher = self.create_publisher(PoseStamped, ROS_GOAL_TOPIC, 10)
        self.command_publisher = (self.create_publisher(String, ROS_COMMAND_TOPIC, 10)
                                  if JSON_TASK_TYPES or CONTROL_COMMANDS else None)
        self.safety_publisher = self.create_publisher(String, ROS_SAFETY_TOPIC, 10)
        self.create_subscription(String, ROS_FEEDBACK_TOPIC, self.ros_to_kafka, 10)
        self.robot_map_frame = ROBOT_MAP_FRAME or None  # pinned from the first pose if not configured
        self.robot_frame_error = None  # set when the robot's map frame changed while running
        self.setup_controller_state()
        self.setup_pose_source()
        if self.contract_gateway is not None:
            self.contract_gateway.setup_extra_sources(self)
        self.setup_joint_state_source()
        self.setup_camera_source()
        self.setup_vlm()
        self.setup_vlm_result()
        self.core.start()

        routes = f"{', '.join(GOAL_POSE_TASK_TYPES)} -> {ROS_GOAL_TOPIC} (PoseStamped)"
        if JSON_TASK_TYPES:
            routes += f", {', '.join(JSON_TASK_TYPES)} -> {ROS_COMMAND_TOPIC} (JSON)"
        if CONTROL_COMMANDS:
            routes += f"; {cfg.topic_command}: {', '.join(CONTROL_COMMANDS)} -> {ROS_COMMAND_TOPIC}"
        self.get_logger().info(
            f"Bridge '{ROBOT_ID}' ({ROBOT_LABEL}): {cfg.topic_task}: {routes}; "
            f"{cfg.topic_safety} -> {ROS_SAFETY_TOPIC}; "
            f"{ROS_FEEDBACK_TOPIC} -> {cfg.topic_feedback} (broker {KAFKA_BROKER})"
        )
        t = MAP_TRANSFORM
        self.get_logger().info(
            f"Map transform lab <- robot: x={t.x:.3f} y={t.y:.3f} z={t.z:.3f} "
            f"yaw={math.degrees(t.yaw):.2f} deg, robot frame '{ROBOT_MAP_FRAME or '(from first pose)'}'"
            if MAP_TRANSFORM_ENABLED else "Map transform: off (goals and poses in the lab frame unchanged)")

    def produce(self, topic: str, key: str, message: dict):
        self.core.produce(topic, key, message)

    # ------------------------------------------------------------ Pose -> Kafka
    def setup_pose_source(self):
        self.latest_pose = None  # {x, y, z, yaw, frame} in the map frame
        self.last_sent_pose = None
        self.last_sent_at = 0.0
        self.last_pose_warning = 0.0

        if POSE_SOURCE == "off":
            self.get_logger().info("Pose publishing disabled (POSE_SOURCE=off)")
            return
        if POSE_SOURCE != "topic":
            raise SystemExit("POSE_SOURCE must be topic or off")
        msg_types = {
            "pose_with_covariance": PoseWithCovarianceStamped,
            "pose_stamped": PoseStamped,
            "odometry": Odometry,
        }
        if POSE_MSG_TYPE not in msg_types:
            raise SystemExit(f"POSE_MSG_TYPE must be one of {', '.join(msg_types)}")
        # Best effort is compatible with reliable and best-effort publishers alike.
        qos = QoSProfile(depth=5, reliability=ReliabilityPolicy.BEST_EFFORT)
        self.create_subscription(msg_types[POSE_MSG_TYPE], POSE_TOPIC, self.on_pose_msg, qos)
        self.create_timer(POSE_INTERVAL, self.publish_pose)
        self.get_logger().info(
            f"Pose: {POSE_TOPIC} ({POSE_MSG_TYPE}) -> {self.core.cfg.topic_state} every {POSE_INTERVAL:g} s")

    def warn_pose(self, text):
        now = time.monotonic()
        if now - self.last_pose_warning > 10:
            self.last_pose_warning = now
            self.get_logger().warn(text)

    def on_pose_msg(self, msg):
        if self.contract_gateway is not None and POSE_MSG_TYPE == "odometry":
            self.contract_gateway.observe_odometry(msg)
        # Odometry / PoseWithCovarianceStamped nest the pose one level deeper than PoseStamped.
        pose = msg.pose.pose if hasattr(msg.pose, "pose") else msg.pose
        q = pose.orientation
        values = (pose.position.x, pose.position.y, pose.position.z, q.x, q.y, q.z, q.w)
        if not all(protocol.is_number(v) for v in values):
            self.warn_pose(f"Skipping pose with non-finite values on {POSE_TOPIC}")
            return
        current = {"x": pose.position.x, "y": pose.position.y, "z": pose.position.z,
                   "yaw": protocol.yaw_from_quaternion(q.x, q.y, q.z, q.w)}
        if MAP_TRANSFORM_ENABLED:
            frame = (msg.header.frame_id or "").lstrip("/")
            if not self.check_robot_frame(frame):
                self.latest_pose = None  # never re-send a stale pose as heartbeat
                return
            self.latest_pose = {**MAP_TRANSFORM.to_lab(current), "frame": POSE_MAP_FRAME}
            return
        frame = (msg.header.frame_id or POSE_MAP_FRAME).lstrip("/")
        if frame != POSE_MAP_FRAME:
            self.warn_pose(f"{POSE_TOPIC} is in frame '{frame}', not '{POSE_MAP_FRAME}' — "
                           "clients and goals use the map frame")
        self.latest_pose = {**current, "frame": frame}

    def check_robot_frame(self, frame: str) -> bool:
        """With MAP_TRANSFORM_ENABLED: is `frame` the robot map the transform was surveyed for?
        Pins it from the first pose if ROBOT_MAP_FRAME is not configured."""
        if not frame:
            self.warn_pose(f"Pose on {POSE_TOPIC} has no header.frame_id; cannot apply the map transform")
            return False
        with self.lock:
            if self.robot_map_frame is None:
                self.robot_map_frame = frame
                self.get_logger().info(f"Map transform: robot map frame pinned to '{frame}' "
                                       f"(lab frame '{POSE_MAP_FRAME}')")
            if frame != self.robot_map_frame:
                self.robot_frame_error = (f"robot pose frame changed from '{self.robot_map_frame}' to "
                                          f"'{frame}'; restart the bridge after re-checking the registration")
                self.warn_pose(self.robot_frame_error)
                return False
        return True

    def publish_pose(self):
        pose = self.latest_pose
        if pose is None:
            return
        now = time.monotonic()
        if not protocol.pose_changed(pose, self.last_sent_pose) and now - self.last_sent_at < POSE_HEARTBEAT:
            return
        self.publish_state()
        self.last_sent_pose = pose
        self.last_sent_at = now

    # ------------------------------------------------------------ Joint states -> Kafka
    def setup_joint_state_source(self):
        self.latest_joints = None  # (names, positions, velocities)
        self.last_sent_joints = None
        self.joints_sent_at = 0.0

        if JOINT_STATE_SOURCE == "off":
            return
        if JOINT_STATE_SOURCE != "topic":
            raise SystemExit("JOINT_STATE_SOURCE must be topic or off")
        qos = QoSProfile(depth=5, reliability=ReliabilityPolicy.BEST_EFFORT)
        self.create_subscription(JointState, JOINT_STATE_TOPIC, self.on_joint_state_msg, qos)
        self.create_timer(JOINT_STATE_INTERVAL, self.publish_joint_state)
        self.get_logger().info(
            f"Joints: {JOINT_STATE_TOPIC} -> {self.core.cfg.topic_state} every {JOINT_STATE_INTERVAL:g} s"
            + (f" ({', '.join(JOINT_NAMES)})" if JOINT_NAMES else ""))

    def on_joint_state_msg(self, msg):
        names, positions, velocities = list(msg.name), list(msg.position), list(msg.velocity or [])
        if JOINT_NAMES:
            keep = [i for i, n in enumerate(names) if n in JOINT_NAMES]
            names = [names[i] for i in keep]
            positions = [positions[i] for i in keep]
            velocities = [velocities[i] for i in keep] if len(velocities) == len(msg.name) else []
        if names and len(positions) == len(names):
            self.latest_joints = (names, positions, velocities if len(velocities) == len(names) else None)

    def publish_joint_state(self):
        if self.latest_joints is None:
            return
        names, positions, velocities = self.latest_joints
        now = time.monotonic()
        if (not protocol.joints_changed(positions, self.last_sent_joints)
                and now - self.joints_sent_at < JOINT_STATE_HEARTBEAT):
            return
        self.publish_state()
        self.last_sent_joints = positions
        self.joints_sent_at = now

    def publish_state(self):
        """agent.state with the latest pose and joint values together."""
        if self.contract_gateway is not None:
            return self.contract_gateway.publish_state(
                self.core, pose=self.latest_pose, joint_state=self.latest_joints,
                transform=MAP_TRANSFORM if MAP_TRANSFORM_ENABLED else None,
                shared_frame=POSE_MAP_FRAME)
        return self.core.publish_state(pose=self.latest_pose, joint_state=self.latest_joints)

    # ------------------------------------------------------------ Camera -> MinIO + Kafka
    def setup_camera_source(self):
        self.latest_frame = None  # newest camera message, replaced on every callback
        self.frame_lock = threading.Lock()
        self.camera_thread = None

        if CAMERA_SOURCE == "off":
            self.get_logger().info("Camera upload disabled (CAMERA_SOURCE=off)")
            return
        if CAMERA_SOURCE != "topic":
            raise SystemExit("CAMERA_SOURCE must be topic or off")
        if CAMERA_MSG_TYPE not in ("image", "compressed"):
            raise SystemExit("CAMERA_MSG_TYPE must be image or compressed")
        if not SENSOR_ID:
            raise SystemExit("Camera upload needs SENSOR_ID, or set CAMERA_SOURCE=off")
        if not (MINIO_ACCESS_KEY and MINIO_SECRET_KEY):
            raise SystemExit("Camera upload needs MINIO_ACCESS_KEY/MINIO_SECRET_KEY, or set CAMERA_SOURCE=off")
        if not MINIO_ENDPOINT:
            raise SystemExit("Camera upload needs MINIO_ENDPOINT or HOST_ADDRESS, or set CAMERA_SOURCE=off")

        # Imported here so the bridge runs without them when the camera is off.
        from minio import Minio
        self.minio = Minio(MINIO_ENDPOINT, access_key=MINIO_ACCESS_KEY,
                           secret_key=MINIO_SECRET_KEY, secure=False)
        if CAMERA_MSG_TYPE == "image":
            from cv_bridge import CvBridge
            self.cv_bridge = CvBridge()

        msg_type = Image if CAMERA_MSG_TYPE == "image" else CompressedImage
        qos = QoSProfile(depth=1, reliability=ReliabilityPolicy.BEST_EFFORT)
        self.create_subscription(msg_type, CAMERA_TOPIC, self.on_camera_msg, qos)

        # Encoding + upload take tens of ms per frame: done in a thread so the
        # executor (tasks, feedback, state) is never blocked by it.
        self.camera_thread = threading.Thread(target=self.camera_loop, daemon=True)
        self.camera_thread.start()
        self.get_logger().info(
            f"Camera: {CAMERA_TOPIC} ({CAMERA_MSG_TYPE}) -> minio {MINIO_ENDPOINT}/{MINIO_BUCKET}/"
            f"{SENSOR_OBJECT_KEY} + {KAFKA_TOPIC_SENSOR} (sensor {SENSOR_ID}) every {CAMERA_INTERVAL:g} s"
        )

    def on_camera_msg(self, msg):
        with self.frame_lock:
            self.latest_frame = msg

    def encode_frame(self, msg):
        """Camera message -> (bytes, content type, width, height); None if it can't be encoded."""
        if CAMERA_MSG_TYPE == "compressed":
            fmt = (msg.format or "").lower()
            content_type = "image/png" if "png" in fmt else "image/jpeg"
            return bytes(msg.data), content_type, None, None
        import cv2
        frame = self.cv_bridge.imgmsg_to_cv2(msg, desired_encoding="bgr8")
        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, CAMERA_JPEG_QUALITY])
        if not ok:
            return None
        return buf.tobytes(), "image/jpeg", int(msg.width), int(msg.height)

    def camera_loop(self):
        while self.running:
            started = time.monotonic()
            with self.frame_lock:
                msg, self.latest_frame = self.latest_frame, None
            if msg is not None:
                try:
                    self.upload_frame(msg)
                except Exception as e:
                    self.get_logger().error(f"Camera upload failed: {e}")
            time.sleep(max(0.05, CAMERA_INTERVAL - (time.monotonic() - started)))

    def upload_frame(self, msg):
        encoded = self.encode_frame(msg)
        if encoded is None:
            self.get_logger().warn("Could not encode camera frame")
            return
        data, content_type, width, height = encoded
        self.minio.put_object(MINIO_BUCKET, SENSOR_OBJECT_KEY, io.BytesIO(data), len(data),
                              content_type=content_type)
        reading = envelope.sensor_reading(ROBOT_ID, SENSOR_ID, SOURCE, "image", bucket=MINIO_BUCKET,
                                     object_key=SENSOR_OBJECT_KEY, content_type=content_type,
                                     width=width, height=height, agent_type=self.core.cfg.agent_type)
        self.produce(KAFKA_TOPIC_SENSOR, ROBOT_ID, reading)

    # ------------------------------------------------------------ VLM questions <-> ROS
    def setup_vlm(self):
        if VLM_SOURCE == "off":
            self.get_logger().info("VLM questions disabled (VLM_SOURCE=off)")
            return
        if VLM_SOURCE != "topic":
            raise SystemExit("VLM_SOURCE must be topic or off")
        self.question_publisher = self.create_publisher(String, ROS_QUESTION_TOPIC, 10)
        self.create_subscription(String, ROS_ANSWER_TOPIC, self.answer_to_kafka, 10)
        self.core.add_handler(KAFKA_TOPIC_QUESTION, self.question_to_ros)
        self.get_logger().info(
            f"VLM: {KAFKA_TOPIC_QUESTION} -> {ROS_QUESTION_TOPIC}, "
            f"{ROS_ANSWER_TOPIC} -> {KAFKA_TOPIC_SENSOR} (sensor {VLM_SENSOR_ID})")

    def question_to_ros(self, raw: bytes):
        """sensor.input inspection task for this robot -> question text on ROS_QUESTION_TOPIC."""
        try:
            message = json.loads(raw.decode("utf-8"))
        except Exception:
            self.get_logger().warn(f"Skipping non-JSON {KAFKA_TOPIC_QUESTION} message")
            return
        question = protocol.parse_inspection(message, ROBOT_ID)
        if question is None:
            return  # another robot's question, or not a valid inspection task
        with self.lock:
            self.last_question = question
        self.question_publisher.publish(String(data=question["question"]))
        self.core.send_feedback(envelope.task_meta(question["task"]), "received")
        self.get_logger().info(f"[QUESTION] {ROS_QUESTION_TOPIC} ({question['task']['payload']['taskId']}): "
                               f"{question['question']}")

    def answer_to_kafka(self, ros_msg: String):
        """VLM answer on ROS (plain text or JSON) -> sensor.data text reading, linked to the
        last inspection task (causationId), and that task's `completed` feedback."""
        text = ros_msg.data.strip()
        answer = {}
        if text.startswith("{"):
            try:
                answer = json.loads(text)
            except json.JSONDecodeError:
                pass
        answer_text = (answer.get("answer") or answer.get("description") or "") if answer else text
        if not answer_text:
            return
        with self.lock:
            last, self.last_question = self.last_question, None
        task = last["task"] if last else None
        reading = envelope.sensor_reading(
            ROBOT_ID, VLM_SENSOR_ID, SOURCE, "text", description=str(answer_text),
            prompt=answer.get("question") or answer.get("prompt") or (last["question"] if last else None),
            task_id=task["payload"]["taskId"] if task else None, agent_type=self.core.cfg.agent_type,
            **(envelope.reply_kwargs(task) if task else {}))
        self.produce(KAFKA_TOPIC_SENSOR, ROBOT_ID, reading)
        if task:
            self.core.send_feedback(envelope.task_meta(task), "completed",
                                    result={"readingId": reading["header"]["messageId"]})
        self.get_logger().info(f"[ANSWER] {reading['payload'].get('taskId', '-')}: {answer_text}")

    # ------------------------------------------------------------ VLM results with image -> MinIO + Kafka
    def setup_vlm_result(self):
        self.vlm_queue = None
        self.vlm_thread = None
        if VLM_RESULT_SOURCE == "off":
            return
        if VLM_RESULT_SOURCE != "topic":
            raise SystemExit("VLM_RESULT_SOURCE must be topic or off")
        if not (MINIO_ACCESS_KEY and MINIO_SECRET_KEY and MINIO_ENDPOINT):
            raise SystemExit("VLM results need MINIO_ENDPOINT (or HOST_ADDRESS) and MINIO_ACCESS_KEY/"
                             "MINIO_SECRET_KEY, or set VLM_RESULT_SOURCE=off")
        # Imported here: only needed with the hsky VLM engine.
        from cv_bridge import CvBridge
        from hsky_vlm_interfaces.msg import VlmResult
        from minio import Minio
        self.vlm_minio = Minio(MINIO_ENDPOINT, access_key=MINIO_ACCESS_KEY,
                               secret_key=MINIO_SECRET_KEY, secure=False)
        self.vlm_cv_bridge = CvBridge()
        self.vlm_queue = queue.Queue(maxsize=3)
        self.create_subscription(VlmResult, VLM_RESULT_TOPIC, self.on_vlm_result,
                                 QoSProfile(depth=5, reliability=ReliabilityPolicy.RELIABLE))
        self.vlm_thread = threading.Thread(target=self.vlm_loop, daemon=True)
        self.vlm_thread.start()
        self.get_logger().info(f"VLM results: {VLM_RESULT_TOPIC} -> minio {MINIO_ENDPOINT}/{MINIO_BUCKET}/"
                               f"{VLM_SENSOR_ID}/vlm/ + {KAFKA_TOPIC_SENSOR}")

    def on_vlm_result(self, result):
        if not str(getattr(result, "answer", "") or "").strip():
            self.get_logger().warn("Skipping VLM result with an empty answer")
            return
        try:
            self.vlm_queue.put_nowait(result)  # never block the executor
        except queue.Full:
            self.get_logger().error("VLM upload queue full; dropping a result")

    def vlm_loop(self):
        while self.running:
            try:
                result = self.vlm_queue.get(timeout=0.25)
            except queue.Empty:
                continue
            try:
                self.publish_vlm_result(result)
            except Exception as e:
                self.get_logger().error(f"VLM result upload failed: {e}")

    def publish_vlm_result(self, result):
        """Upload the image first; the reading is only sent if the upload worked, so it
        never points to a missing object."""
        import cv2
        image = result.image
        frame = self.vlm_cv_bridge.imgmsg_to_cv2(image, desired_encoding="bgr8")
        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, CAMERA_JPEG_QUALITY])
        if not ok:
            raise ValueError("could not encode the VLM image")
        data = buf.tobytes()
        result_id = "".join(c if c.isalnum() or c in "-_." else "_"
                            for c in str(getattr(result, "result_id", "") or "")) or uuid.uuid4().hex
        object_key = f"{VLM_SENSOR_ID}/vlm/{result_id}.jpg"
        self.vlm_minio.put_object(MINIO_BUCKET, object_key, io.BytesIO(data), len(data),
                                  content_type="image/jpeg")
        with self.lock:
            last, self.last_question = self.last_question, None
        task = last["task"] if last else None
        reading = envelope.sensor_reading(
            ROBOT_ID, VLM_SENSOR_ID, SOURCE, "image", bucket=MINIO_BUCKET, object_key=object_key,
            content_type="image/jpeg", width=int(image.width), height=int(image.height),
            description=str(result.answer).strip(),
            prompt=str(getattr(result, "prompt", "") or "") or (last["question"] if last else None),
            task_id=task["payload"]["taskId"] if task else None, agent_type=self.core.cfg.agent_type,
            **(envelope.reply_kwargs(task) if task else {}))
        self.produce(KAFKA_TOPIC_SENSOR, ROBOT_ID, reading)
        if task:
            self.core.send_feedback(envelope.task_meta(task), "completed",
                                    result={"readingId": reading["header"]["messageId"]})
        self.get_logger().info(f"[VLM RESULT] {object_key} -> {KAFKA_TOPIC_SENSOR}")

    # ------------------------------------------------------------ Kafka -> ROS
    def execute(self, task: dict, meta: dict):
        """Accepted task -> the robot's controller (called by AgentCore)."""
        task_type = meta["taskType"]
        if task_type in JSON_TASK_TYPES:
            flat = (protocol.flat_task(task, MAP_TRANSFORM, ROBOT_MAP_FRAME or None)
                    if MAP_TRANSFORM_ENABLED else protocol.flat_task(task))
            self.command_publisher.publish(String(data=json.dumps(flat)))
            self.get_logger().info(f"[TASK] {ROS_COMMAND_TOPIC} {task_type} ({meta['taskId']})"
                                   + (" (points converted from the lab frame)" if MAP_TRANSFORM_ENABLED else ""))
            return
        transform = robot_frame = None
        if MAP_TRANSFORM_ENABLED:
            with self.lock:
                robot_frame, frame_error = self.robot_map_frame, self.robot_frame_error
            if frame_error:
                raise RuntimeError(frame_error)
            if not robot_frame:
                raise RuntimeError("robot map frame unknown: no pose received yet (set ROBOT_MAP_FRAME)")
            transform = MAP_TRANSFORM
        pose = task_to_pose_stamped(task, self.get_clock().now().to_msg(), transform, robot_frame)
        if FEEDBACK_SOURCE == "controller_state":
            self.start_goal_tracking(meta)
        self.goal_publisher.publish(pose)
        p = pose.pose.position
        self.get_logger().info(
            f"[GOAL] {ROS_GOAL_TOPIC} x={p.x:.2f} y={p.y:.2f} z={p.z:.2f} "
            f"yaw={float(task['payload']['params']['goal'].get('yaw') or 0.0):.2f} frame={pose.header.frame_id}"
            + (" (converted from the lab frame)" if transform else "")
        )

    # ------------------------------------------------------------ Controller state -> feedback
    def setup_controller_state(self):
        self.goal_task = None  # {taskId, tracking, status, state} of the goal the state strings belong to
        if FEEDBACK_SOURCE != "controller_state":
            return
        # Reliable + volatile (default): no replay of an old latched state on startup.
        qos = QoSProfile(depth=10, reliability=ReliabilityPolicy.RELIABLE)
        self.create_subscription(String, ROS_CONTROLLER_STATE_TOPIC, self.on_controller_state, qos)
        self.get_logger().info(
            f"Controller state: {ROS_CONTROLLER_STATE_TOPIC} -> {self.core.cfg.topic_feedback} for "
            f"{', '.join(GOAL_POSE_TASK_TYPES)} goals (GOAL_REACHED "
            f"{'after TRACKING' if REQUIRE_TRACKING_FOR_COMPLETION else 'always'} -> completed)")

    def start_goal_tracking(self, meta: dict):
        """A new goal: the state strings belong to it from now on; an unfinished previous
        goal is reported as preempted (the controller drops it for the new one)."""
        with self.lock:
            previous, self.goal_task = self.goal_task, {
                "taskId": meta["taskId"], "tracking": False, "status": None, "state": None}
        if previous and previous["taskId"] != meta["taskId"] and previous["taskId"] in self.core.in_flight:
            self.core.controller_feedback(
                {"taskId": previous["taskId"], "status": "failed", "errorCode": "PREEMPTED",
                 "message": f"preempted by {meta['taskId']}"}, fallback_pose=self.latest_pose)

    def on_controller_state(self, ros_msg: String):
        state = (ros_msg.data or "").strip()
        with self.lock:
            goal = self.goal_task
            if goal is None:
                status = None
            else:
                status, goal["tracking"] = protocol.controller_state_status(
                    state, goal["tracking"], REQUIRE_TRACKING_FOR_COMPLETION)
                changed = state != goal["state"]
                goal["state"] = state
                if status is None or (status == goal["status"] == "running" and not changed):
                    status = None  # nothing new for Kafka
                else:
                    goal["status"] = status
                if status in protocol.TERMINAL:
                    self.goal_task = None
        if goal is None:
            self.get_logger().info(f"[STATE] {state} (no active goal)")
            return
        if status is None:
            if state.upper() in protocol.SUCCESS_STATES:
                self.get_logger().warn(f"[STATE] {state} ignored for {goal['taskId']}: "
                                       "no TRACKING since the goal was sent (previous goal's arrival)")
            return
        fb = {"taskId": goal["taskId"], "status": status, "message": f"Controller state: {state}"}
        if status == "completed":
            fb["progress"] = 1.0
        elif status == "failed":
            fb["errorCode"] = f"CONTROLLER_{state.upper()}"
        self.core.controller_feedback(fb, fallback_pose=self.latest_pose)
        self.get_logger().info(f"[STATE] {state} -> {goal['taskId']} {status}")

    def control(self, payload: dict, header: dict):
        """agent.command pause / resume / stop / cancel -> JSON on ROS_COMMAND_TOPIC (called by AgentCore)."""
        if payload["command"] not in CONTROL_COMMANDS:
            self.get_logger().warn(f"Command '{payload['command']}' is not forwarded (CONTROL_COMMANDS)")
            return
        command = {"command": payload["command"], "messageId": header.get("messageId")}
        for key in ("taskId", "reason"):
            if payload.get(key):
                command[key] = payload[key]
        self.command_publisher.publish(String(data=json.dumps(command)))
        self.get_logger().info(f"[COMMAND] {ROS_COMMAND_TOPIC} {payload['command']}")

    def on_safety(self, payload: dict, header: dict):
        """agent.safety event -> JSON on ROS_SAFETY_TOPIC (called by AgentCore)."""
        event = {"event": payload["event"], "messageId": header.get("messageId"), "source": header.get("source")}
        for key in ("reason", "zone", "pose"):
            if payload.get(key):
                event[key] = payload[key]
        self.safety_publisher.publish(String(data=json.dumps(event)))
        self.get_logger().warn(f"[SAFETY] {ROS_SAFETY_TOPIC} {payload['event']}")

    # ------------------------------------------------------------ ROS -> Kafka
    def ros_to_kafka(self, ros_msg: String):
        try:
            fb = json.loads(ros_msg.data)
        except json.JSONDecodeError:
            self.get_logger().error(f"ROS feedback is not valid JSON: {ros_msg.data}")
            return
        if isinstance(fb, dict):
            self.core.controller_feedback(fb, fallback_pose=self.latest_pose)

    def destroy_node(self):
        self.running = False
        if self.camera_thread is not None:
            self.camera_thread.join(timeout=CAMERA_INTERVAL + 2)
        if self.vlm_thread is not None:
            self.vlm_thread.join(timeout=3)
        self.core.stop()
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = KafkaRos2Bridge()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()
