"""Message envelope 2.0: builders and checks, without ROS, Kafka or jsonschema.

Every message is {header, payload, extension?} (schemas/envelope.v2.schema.json):

  agent.task      task           backbone -> agent   navigation | transport | manipulation | confirmation
  sensor.input    task           backbone -> agent   inspection
  agent.command   command        backbone -> agent   stop | pause | resume | cancel | ping
  agent.safety    safety         both directions     emergencyStop | protectiveStop | zoneViolation | release
  agent.feedback  feedback       agent -> backbone   received | running | completed | failed
  agent.state     state          agent -> backbone   pose, jointState, batteryPct, availability
  sensor.data     sensorReading  agent -> backbone   image | text

The Kafka key is header.agentId on every topic. A reply (feedback, the state
answering a ping, the reading answering an inspection) carries
causationId = messageId of the message it answers and copies its correlationId.

The check_* functions mirror the JSON Schemas for the fields a service relies
on, so adapters can reject a bad message without a jsonschema dependency; the
tests validate every builder against the schemas themselves.
"""
import math
import uuid
from datetime import datetime, timezone

SCHEMA_VERSION = "2.0"
SCHEMA_MAJOR = "2"

MESSAGE_TYPES = ("task", "feedback", "state", "command", "safety", "sensorReading")
TASK_TYPES = ("navigation", "transport", "manipulation", "confirmation", "inspection")
FEEDBACK_STATUSES = ("received", "running", "completed", "failed")
COMMANDS = ("stop", "pause", "resume", "cancel", "ping")
SAFETY_EVENTS = ("emergencyStop", "protectiveStop", "zoneViolation", "release")
MANIPULATION_ACTIONS = ("grab", "pick", "place")

HEADER_REQUIRED = ("schemaVersion", "messageId", "messageType", "timestamp", "agentId", "source")
HEADER_OPTIONAL = ("agentType", "projectId", "siteId", "correlationId", "causationId")

TOPICS = {
    "task": "agent.task",
    "inspection": "sensor.input",
    "command": "agent.command",
    "safety": "agent.safety",
    "feedback": "agent.feedback",
    "state": "agent.state",
    "sensorReading": "sensor.data",
}


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_iso(value):
    """ISO 8601 date-time -> aware datetime, None if missing or unparsable."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _nonempty(v) -> bool:
    return isinstance(v, str) and bool(v.strip())


# --------------------------------------------------------------------------- build

def header(message_type: str, agent_id: str, source: str, *, agent_type=None, project_id=None,
           site_id=None, correlation_id=None, causation_id=None, message_id=None, timestamp=None) -> dict:
    """A 2.0 header. Optional fields are left out when empty (the header rejects null)."""
    h = {
        "schemaVersion": SCHEMA_VERSION,
        "messageId": message_id or str(uuid.uuid4()),
        "messageType": message_type,
        "timestamp": timestamp or utc_now_iso(),
        "agentId": str(agent_id),
        "source": str(source),
    }
    for key, value in (("agentType", agent_type), ("projectId", project_id), ("siteId", site_id),
                       ("correlationId", correlation_id), ("causationId", causation_id)):
        if value not in (None, ""):
            h[key] = str(value)
    return h


def envelope(message_type: str, agent_id: str, source: str, payload: dict, extension=None, **header_kw) -> dict:
    msg = {"header": header(message_type, agent_id, source, **header_kw), "payload": payload}
    if extension:
        msg["extension"] = extension
    return msg


def split(msg):
    """msg -> (header, payload, extension); empty dicts for missing parts."""
    if not isinstance(msg, dict):
        return {}, {}, {}
    parts = (msg.get("header"), msg.get("payload"), msg.get("extension"))
    return tuple(p if isinstance(p, dict) else {} for p in parts)


def reply_kwargs(original: dict) -> dict:
    """Header arguments for a reply to `original`: causationId, correlationId, project and site."""
    h = split(original)[0]
    return {
        "causation_id": h.get("messageId"),
        "correlation_id": h.get("correlationId"),
        "project_id": h.get("projectId"),
        "site_id": h.get("siteId"),
    }


def _pose(pose: dict, digits: int = 3) -> dict:
    out = {k: round(float(pose[k]), digits) for k in ("x", "y", "z") if is_number(pose.get(k))}
    if is_number(pose.get("yaw")):
        out["yaw"] = round(float(pose["yaw"]), 4)
    if pose.get("frame"):
        out["frame"] = str(pose["frame"])
    return out


def task_message(agent_id: str, source: str, task_id: str, task_type: str, params: dict,
                 target=None, expires_at=None, extension=None, **header_kw) -> dict:
    """agent.task (or sensor.input for inspection). `target` = {globalId, ifcType?, space?}."""
    payload = {"taskId": str(task_id), "taskType": task_type}
    if target:
        payload["target"] = dict(target)
    if expires_at:
        payload["expiresAt"] = expires_at
    payload["params"] = dict(params or {})
    return envelope("task", agent_id, source, payload, extension, **header_kw)


def task_meta(task: dict) -> dict:
    """What every feedback for `task` copies from it (see feedback_message)."""
    h, p, _ = split(task)
    return {
        "messageId": h.get("messageId"),
        "correlationId": h.get("correlationId"),
        "projectId": h.get("projectId"),
        "siteId": h.get("siteId"),
        "taskId": str(p.get("taskId") or ""),
        "taskType": p.get("taskType") if p.get("taskType") in TASK_TYPES else None,
        "target": p.get("target") if isinstance(p.get("target"), dict) else None,
    }


def feedback_message(meta: dict, status: str, agent_id: str, source: str, *, agent_type=None,
                     message=None, progress=None, pose=None, error_code=None, result=None,
                     execution_duration_ms=None, duplicate=False, extension=None) -> dict:
    """agent.feedback for the task described by `meta` (task_meta)."""
    payload = {"taskId": meta.get("taskId") or "unknown"}
    if meta.get("taskType"):
        payload["taskType"] = meta["taskType"]
    if meta.get("target"):
        payload["target"] = meta["target"]
    payload["status"] = status
    if is_number(progress):
        payload["progress"] = round(min(max(float(progress), 0.0), 1.0), 3)
    if error_code:
        payload["errorCode"] = str(error_code)
    if message:
        payload["message"] = str(message)
    if isinstance(pose, dict):
        payload["pose"] = _pose(pose)
    if is_number(execution_duration_ms):
        payload["executionDurationMs"] = round(float(execution_duration_ms), 1)
    if duplicate:
        payload["duplicate"] = True
    if result:
        payload["result"] = result
    return envelope("feedback", agent_id, source, payload, extension, agent_type=agent_type,
                    causation_id=meta.get("messageId") or "unknown", correlation_id=meta.get("correlationId"),
                    project_id=meta.get("projectId"), site_id=meta.get("siteId"))


def state_message(agent_id: str, source: str, *, pose=None, joint_state=None, battery_pct=None,
                  availability=None, active_task_id=..., extension=None, **header_kw) -> dict:
    """agent.state with whatever the agent has. joint_state = (names, positions[, velocities])."""
    payload = {}
    if isinstance(pose, dict):
        payload["pose"] = _pose(pose)
        payload["pose"].setdefault("frame", "map")
    if joint_state is not None:
        names, positions, *rest = joint_state
        js = {"name": [str(n) for n in names], "position": [round(float(p), 5) for p in positions]}
        velocities = rest[0] if rest else None
        if velocities is not None and len(velocities) == len(js["name"]):
            js["velocity"] = [round(float(v), 5) for v in velocities]
        payload["jointState"] = js
    if is_number(battery_pct):
        payload["batteryPct"] = round(min(max(float(battery_pct), 0.0), 100.0), 1)
    if availability:
        payload["availability"] = availability
    if active_task_id is not ...:
        payload["activeTaskId"] = active_task_id
    return envelope("state", agent_id, source, payload, extension, **header_kw)


def command_message(agent_id: str, source: str, command: str, task_id=None, reason=None, **header_kw) -> dict:
    payload = {"command": command}
    if task_id:
        payload["taskId"] = str(task_id)
    if reason:
        payload["reason"] = str(reason)
    return envelope("command", agent_id, source, payload, **header_kw)


def safety_message(agent_id: str, source: str, event: str, reason=None, zone=None, pose=None, **header_kw) -> dict:
    payload = {"event": event}
    if reason:
        payload["reason"] = str(reason)
    if zone:
        payload["zone"] = dict(zone)
    if isinstance(pose, dict):
        payload["pose"] = _pose(pose)
    return envelope("safety", agent_id, source, payload, **header_kw)


def sensor_reading(agent_id: str, sensor_id: str, source: str, data_type: str, *, bucket=None, object_key=None,
                   content_type=None, width=None, height=None, description=None, prompt=None,
                   task_id=None, captured_at=None, **header_kw) -> dict:
    """sensor.data. Pass reply_kwargs(task) as header_kw when answering an inspection task."""
    payload = {"sensorId": str(sensor_id), "dataType": data_type}
    for key, value in (("capturedAt", captured_at), ("bucket", bucket), ("objectKey", object_key),
                       ("contentType", content_type), ("description", description), ("prompt", prompt),
                       ("taskId", task_id)):
        if value not in (None, ""):
            payload[key] = value
    if width and height:
        payload["width"], payload["height"] = int(width), int(height)
    return envelope("sensorReading", agent_id, source, payload, **header_kw)


# --------------------------------------------------------------------------- check

def check_header(msg, message_type=None) -> str:
    """Strict header check (envelope.v2). Returns an error string or ''."""
    if not isinstance(msg, dict) or not isinstance(msg.get("header"), dict):
        return "message has no header object"
    if not isinstance(msg.get("payload"), dict):
        return "message has no payload object"
    unknown = set(msg) - {"header", "payload", "extension"}
    if unknown:
        return f"unknown top-level field(s): {', '.join(sorted(unknown))}"
    h = msg["header"]
    unknown = set(h) - set(HEADER_REQUIRED) - set(HEADER_OPTIONAL)
    if unknown:
        return f"unknown header field(s): {', '.join(sorted(unknown))}"
    for field in HEADER_REQUIRED:
        if not _nonempty(h.get(field)):
            return f"header.{field} must be a non-empty string"
    for field in HEADER_OPTIONAL:
        if field in h and not isinstance(h[field], str):
            return f"header.{field} must be a string"
    if h["schemaVersion"].split(".")[0] != SCHEMA_MAJOR:
        return f"unsupported schemaVersion '{h['schemaVersion']}' (expected {SCHEMA_MAJOR}.x)"
    if h["messageType"] not in MESSAGE_TYPES:
        return f"unknown messageType '{h['messageType']}'"
    if message_type and h["messageType"] != message_type:
        return f"expected messageType '{message_type}', got '{h['messageType']}'"
    if parse_iso(h["timestamp"]) is None:
        return "header.timestamp must be an ISO 8601 date-time"
    if h["messageType"] == "feedback" and not _nonempty(h.get("causationId")):
        return "feedback requires header.causationId"
    ext = msg.get("extension")
    if ext is not None:
        if not isinstance(ext, dict):
            return "extension must be an object"
        if set(ext) - {"eval"} and not _nonempty(ext.get("schemaRef")):
            return "extension requires schemaRef"
    return ""


def _position_error(value, name: str) -> str:
    if not isinstance(value, dict) or not all(is_number(value.get(k)) for k in ("x", "y", "z")):
        return f"{name} requires numeric x, y, z"
    if "yaw" in value and not is_number(value["yaw"]):
        return f"{name}.yaw must be a number (radians)"
    return ""


def _element_error(value, name: str) -> str:
    if not isinstance(value, dict) or not _nonempty(value.get("globalId")):
        return f"{name}.globalId must be a non-empty string"
    return ""


def check_params(task_type: str, params) -> str:
    """Check payload.params for `task_type`. Returns an error string or ''."""
    if not isinstance(params, dict):
        return "payload.params must be an object"
    if task_type == "navigation":
        return _position_error(params.get("goal"), "navigation goal") or (
            _position_error(params["initial"], "navigation initial") if "initial" in params else "")
    if task_type == "transport":
        return (_element_error(params.get("load"), "transport load")
                or _position_error(params.get("pickup"), "transport pickup")
                or _position_error(params.get("dropoff"), "transport dropoff"))
    if task_type == "manipulation":
        if params.get("action") not in MANIPULATION_ACTIONS:
            return f"manipulation action must be one of {', '.join(MANIPULATION_ACTIONS)}"
        if params["action"] == "grab":
            for field in ("mode", "parent", "child"):
                if not isinstance(params.get(field), str):
                    return f"manipulation grab requires '{field}'"
        if "objectPose" in params:
            return _position_error(params["objectPose"], "manipulation objectPose")
        return ""
    if task_type == "confirmation":
        return "" if _nonempty(params.get("prompt")) else "confirmation requires a prompt"
    if task_type == "inspection":
        return "" if _nonempty(params.get("question")) else "inspection requires a question"
    return f"unknown taskType '{task_type}'"


def check_task(msg, supported_task_types=TASK_TYPES) -> str:
    """Check a task message (task.v2). Returns an error string or ''."""
    err = check_header(msg, "task")
    if err:
        return err
    p = msg["payload"]
    if not _nonempty(p.get("taskId")):
        return "payload.taskId must be a non-empty string"
    task_type = p.get("taskType")
    if task_type not in TASK_TYPES:
        return f"unknown taskType '{task_type}'"
    if task_type != "inspection" or "target" in p:
        err = _element_error(p.get("target"), "payload.target")
        if err:
            return err
    if "expiresAt" in p and parse_iso(p["expiresAt"]) is None:
        return "payload.expiresAt must be an ISO 8601 date-time"
    err = check_params(task_type, p.get("params"))
    if err:
        return err
    if task_type not in supported_task_types:
        return f"taskType '{task_type}' not supported (supported: {', '.join(supported_task_types)})"
    return ""


def check_command(msg) -> str:
    err = check_header(msg, "command")
    if err:
        return err
    p = msg["payload"]
    if p.get("command") not in COMMANDS:
        return f"command must be one of {', '.join(COMMANDS)}"
    if p["command"] == "cancel" and not _nonempty(p.get("taskId")):
        return "cancel requires payload.taskId"
    return ""


def check_safety(msg) -> str:
    err = check_header(msg, "safety")
    if err:
        return err
    if msg["payload"].get("event") not in SAFETY_EVENTS:
        return f"event must be one of {', '.join(SAFETY_EVENTS)}"
    return ""
