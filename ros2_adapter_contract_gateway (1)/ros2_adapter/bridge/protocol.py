"""Adapter-side protocol helpers, without ROS or Kafka dependencies.

Used by the ROS 2 bridge (kafka_ros2_bridge.py), the agent core, the simulated
agents and the mock robot, so all of them speak exactly the same protocol, and
testable without a ROS installation. The messages themselves (envelope 2.0,
topics, builders, checks) are in envelope.py; this module adds what an adapter
needs around them: status words, benchmark / expiry handling, change detection
and quaternions.

Schemas: ../schemas/
"""
import math

import envelope as env
from envelope import is_number, parse_iso, utc_now_iso  # noqa: F401  (re-exported for the adapters)

STATUS_ALIASES = {
    "executing": "running", "in_progress": "running", "in-progress": "running", "started": "running",
    "done": "completed", "success": "completed", "succeeded": "completed", "finished": "completed",
    "error": "failed", "fail": "failed", "aborted": "failed", "rejected": "failed",
}
TERMINAL = ("completed", "failed")
SUPPORTED_TASK_TYPES = ("navigation",)

POSE_MIN_MOVE = 0.01  # m — smaller changes count as "unchanged"
POSE_MIN_TURN = math.radians(0.5)
JOINT_MIN_DELTA = 0.001  # rad or m — smaller joint changes count as "unchanged"


def parse_iso_ns(value):
    """ISO 8601 date-time -> ns since the epoch, None if missing or unparsable."""
    dt = parse_iso(value)
    return None if dt is None else int(dt.timestamp() * 1_000_000) * 1000


def eval_block(msg: dict):
    """The task's extension.eval (evaluation timestamps and flags), None if it has none."""
    ev = env.split(msg)[2].get("eval")
    return ev if isinstance(ev, dict) else None


def is_benchmark(task: dict) -> bool:
    """extension.eval.benchmark: acknowledged (received + completed), never executed."""
    return bool((eval_block(task) or {}).get("benchmark"))


def expires_at_ns(task: dict):
    """The task's payload.expiresAt in ns, None if it has none."""
    return parse_iso_ns(env.split(task)[1].get("expiresAt"))


def normalize_status(raw) -> str:
    """Map the robot's own words (done, executing, error, ...) to running/completed/failed."""
    s = str(raw or "").strip().lower()
    return STATUS_ALIASES.get(s, s)


def validate_task(task: dict, robot_label: str = "this robot", supported=SUPPORTED_TASK_TYPES) -> str:
    """envelope.check_task plus what an adapter needs: goals in the map frame.
    Returns an error string or ''."""
    error = env.check_task(task, supported_task_types=env.TASK_TYPES)
    if error:
        return error
    payload = task["payload"]
    params = payload["params"]
    for name in ("goal", "initial", "pickup", "dropoff", "objectPose"):
        frame = params.get(name, {}).get("frame", "map") if isinstance(params.get(name), dict) else "map"
        if frame != "map":
            return f"unsupported {name} frame '{frame}' (expected 'map')"
    if payload["taskType"] not in supported:
        return (f"taskType '{payload['taskType']}' not supported by {robot_label} "
                f"(supported: {', '.join(supported) or 'none'})")
    return ""


def yaw_to_quaternion(yaw: float) -> tuple:
    """Yaw about z (rad) -> quaternion (x, y, z, w), roll = pitch = 0."""
    return 0.0, 0.0, math.sin(yaw / 2.0), math.cos(yaw / 2.0)


def yaw_from_quaternion(x: float, y: float, z: float, w: float) -> float:
    """Rotation about z (rad) of a quaternion."""
    return math.atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z))


def pose_changed(pose: dict, prev) -> bool:
    """True if the robot moved > 1 cm or turned > 0.5° since `prev`."""
    return prev is None or (
        math.hypot(pose["x"] - prev["x"], pose["y"] - prev["y"]) >= POSE_MIN_MOVE
        or abs(math.remainder(pose["yaw"] - prev["yaw"], math.tau)) >= POSE_MIN_TURN
    )


def joints_changed(positions, prev) -> bool:
    """True if any joint moved by more than JOINT_MIN_DELTA since `prev` (same order)."""
    return prev is None or len(prev) != len(positions) or any(
        abs(a - b) >= JOINT_MIN_DELTA for a, b in zip(positions, prev))


# --------------------------------------------------------------------------- fixed map registration
class MapTransform:
    """Fixed planar registration T_lab_robot between the shared lab frame (the frame of
    tasks and agent.state, called "map" on Kafka) and a robot's own localisation map
    (e.g. MOLA): p_lab = Rz(yaw) * p_robot + t, yaw_lab = yaw_robot + yaw.

    It is surveyed once and configured, never estimated or looked up from TF; the robot's
    navigation keeps working in its own map. Poses go robot -> lab (to_lab), goals
    lab -> robot (to_robot)."""

    def __init__(self, x=0.0, y=0.0, z=0.0, yaw=0.0):
        values = (x, y, z, yaw)
        if not all(is_number(v) for v in values):
            raise ValueError("map transform x, y, z, yaw must be finite numbers")
        self.x, self.y, self.z, self.yaw = (float(v) for v in values)

    @classmethod
    def from_degrees(cls, x=0.0, y=0.0, z=0.0, yaw_deg=0.0):
        return cls(x, y, z, math.radians(float(yaw_deg)))

    def to_lab(self, pose: dict) -> dict:
        c, s = math.cos(self.yaw), math.sin(self.yaw)
        out = {"x": self.x + c * pose["x"] - s * pose["y"], "y": self.y + s * pose["x"] + c * pose["y"],
               "z": self.z + pose.get("z", 0.0)}
        if is_number(pose.get("yaw")):
            out["yaw"] = math.remainder(pose["yaw"] + self.yaw, math.tau)
        return out

    def to_robot(self, pose: dict) -> dict:
        c, s = math.cos(self.yaw), math.sin(self.yaw)
        dx, dy = pose["x"] - self.x, pose["y"] - self.y
        out = {"x": c * dx + s * dy, "y": -s * dx + c * dy, "z": pose.get("z", 0.0) - self.z}
        if is_number(pose.get("yaw")):
            out["yaw"] = math.remainder(pose["yaw"] - self.yaw, math.tau)
        return out


# --------------------------------------------------------------------------- controller state strings
# Controllers that report a plain state string (std_msgs/String, e.g. the Husky's
# navigation_controller/state) instead of {taskId, status}. The string carries no task id,
# so it is linked to the one goal the bridge forwarded last.
PREPARING_STATES = frozenset({"READY", "DISABLED", "BLOCKED_WAITING_FOR_PLAN"})
TRACKING_STATES = frozenset({"TRACKING", "TRACKING_FORWARD", "TRACKING_REVERSE"})
SUCCESS_STATES = frozenset({"GOAL_REACHED"})
FAILURE_STATES = frozenset({"FAILED", "FAILURE", "ERROR", "ABORTED", "REJECTED"})


def controller_state_status(state: str, tracking_seen: bool, require_tracking: bool = True):
    """(status, tracking) for one controller state string of the active goal.

    status is running / completed / failed, or None when the state says nothing new
    about the goal (preparing states, or GOAL_REACHED before any TRACKING of this goal,
    which is the previous goal's arrival). tracking tells whether the goal is now known
    to have been driven (a TRACKING* state seen). Unknown states count as running."""
    s = (state or "").strip().upper()
    tracking = tracking_seen or s in TRACKING_STATES
    if s in SUCCESS_STATES:
        return ("completed" if tracking or not require_tracking else None), tracking
    if s in FAILURE_STATES:
        return "failed", tracking
    if not s or s in PREPARING_STATES:
        return None, tracking
    return "running", tracking


def transform_points(value, transform: "MapTransform", frame=None):
    """Copy of a task's params with every point ({x, y, ...} with numeric x and y, at any
    depth, e.g. a transport's pickup / dropoff) converted lab -> robot frame (to_robot).
    Other keys of a point are kept; its "frame" becomes `frame` if given."""
    if isinstance(value, list):
        return [transform_points(v, transform, frame) for v in value]
    if not isinstance(value, dict):
        return value
    out = {k: transform_points(v, transform, frame) for k, v in value.items()}
    if is_number(value.get("x")) and is_number(value.get("y")):
        pose = {"x": value["x"], "y": value["y"], "z": value.get("z") if is_number(value.get("z")) else 0.0}
        if is_number(value.get("yaw")):
            pose["yaw"] = value["yaw"]
        converted = transform.to_robot(pose)
        out.update({k: v for k, v in converted.items() if k != "z" or "z" in value})
        if frame and "frame" in value:
            out["frame"] = frame
    return out


def flat_task(task: dict, transform: "MapTransform | None" = None, frame=None) -> dict:
    """Task without the envelope, for controllers that take one JSON object
    (e.g. the crane on ROS_COMMAND_TOPIC): {taskId, taskType, messageId,
    correlationId, agentId, target?, params, extension?}. With `transform`, every point in
    params / target is converted from the lab frame into the controller's frame."""
    h, p, ext = env.split(task)
    flat = {
        "taskId": p.get("taskId"),
        "taskType": p.get("taskType"),
        "messageId": h.get("messageId"),
        "correlationId": h.get("correlationId") or "",
        "agentId": h.get("agentId"),
        "params": p.get("params") or {},
    }
    if transform is not None:  # points lab -> the controller's own frame
        flat["params"] = transform_points(flat["params"], transform, frame)
        if p.get("target"):
            p = {**p, "target": transform_points(p["target"], transform, frame)}
    if p.get("target"):
        flat["target"] = p["target"]
    ext = {k: v for k, v in ext.items() if k != "eval"}
    if ext:
        flat["extension"] = ext
    return flat


def parse_inspection(message, agent_id: str):
    """sensor.input message -> {question, sensorId, task} if it is a valid inspection
    task for `agent_id`, else None (another agent's question or an invalid message)."""
    if not isinstance(message, dict) or env.split(message)[0].get("agentId") != agent_id:
        return None
    if env.check_task(message, supported_task_types=("inspection",)):
        return None
    params = message["payload"]["params"]
    return {"question": params["question"].strip(), "sensorId": params.get("sensorId"), "task": message}
