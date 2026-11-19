"""Lossless Navigation Task extraction and checked legacy Kafka projection."""
from __future__ import annotations

import math


def _yaw(quaternion: dict) -> float:
    values = tuple(float(quaternion[k]) for k in ("x", "y", "z", "w"))
    if not all(math.isfinite(v) for v in values):
        raise ValueError("Non-finite quaternion")
    x, y, z, w = values
    if abs(x*x + y*y + z*z + w*w - 1.0) > 0.01:
        raise ValueError("Unnormalized goal quaternion")
    if abs(x) > 1e-4 or abs(y) > 1e-4:
        raise ValueError("Non-planar goal quaternion cannot be projected to Kafka yaw")
    return math.atan2(2.0*(w*z + x*y), 1.0 - 2.0*(y*y + z*z))


def extract_navigation_task(message: dict, config: dict):
    """Verify the complete embedded contract and agreement with legacy payload."""
    from backbone_contracts.models.task import Task

    h = message["header"]
    p = message["payload"]
    ext = message.get("extension") or {}
    ibrc = ext.get("ibrc") if isinstance(ext, dict) else None
    if not isinstance(ibrc, dict) or ibrc.get("contractType") != "navigation_task":
        raise ValueError("Navigation task requires the complete contract extension")
    if ext.get("schemaRef") != "ext.ibrc.navigation_task.v1":
        raise ValueError("Unknown navigation-task extension schemaRef")
    if not isinstance(ibrc.get("contract"), dict):
        raise ValueError("Missing navigation-task contract object")
    task = Task.from_dict(ibrc["contract"])
    if task.task_type != "navigation" or task.get_value("schema_version") != "1.8":
        raise ValueError("Contract is not a Navigation Task v1.8")
    if p.get("taskType") != "navigation" or p.get("taskId") != task.task_id:
        raise ValueError("Kafka task ID/type disagrees with contract")
    if task.robot_id != config["robot"]["robot_id"] or h.get("agentId") != config["robot"]["kafka_agent_id"]:
        raise ValueError("Navigation task addressed to the wrong robot")
    goal = task.get_value("goal_pose")
    legacy = p.get("params", {}).get("goal")
    if not isinstance(goal, dict) or not isinstance(legacy, dict):
        raise ValueError("Missing navigation goal")
    expected_frame = config.get("pipelines", {}).get("navigation_task", {}).get("contract_goal_frame")
    # An alias is an agreed metadata mapping, NOT evidence that the physical maps are registered.
    if not expected_frame or goal["frame_id"] != expected_frame:
        raise ValueError("Goal frame is not the explicitly configured contract frame")
    if legacy.get("frame", "map") != "map":
        raise ValueError("Legacy Kafka navigation frame must be map")
    for axis in ("x", "y", "z"):
        if not math.isfinite(float(legacy[axis])) or abs(float(legacy[axis]) - goal["position"][axis]) > 0.001:
            raise ValueError(f"Kafka goal {axis} disagrees with contract")
    expected_yaw = _yaw(goal["orientation"])
    actual_yaw = float(legacy.get("yaw", 0.0))
    if not math.isfinite(actual_yaw) or abs(math.remainder(expected_yaw - actual_yaw, 2*math.pi)) > 1e-4:
        raise ValueError("Kafka goal yaw disagrees with contract")
    # target.globalId belongs to Tamira's representation. No BIM/zone association is invented.
    return task


def navigation_to_kafka(task, config: dict, *, target_global_id: str, source: str = "contract_gateway") -> dict:
    """Build a legacy-compatible envelope from the contract, using explicit target ID."""
    import envelope
    data = task.to_dict()
    if task.task_type != "navigation":
        raise ValueError("Not a navigation task")
    goal = data["goal_pose"]
    frame = config.get("pipelines", {}).get("navigation_task", {}).get("contract_goal_frame")
    if not frame or frame != goal["frame_id"]:
        raise ValueError("Configure the contract goal frame explicitly")
    if not target_global_id or not target_global_id.strip():
        raise ValueError("An explicit Kafka target.globalId is required")
    message = envelope.task_message(
        config["robot"]["kafka_agent_id"], source, task.task_id, "navigation",
        {"goal": {**goal["position"], "yaw": _yaw(goal["orientation"]), "frame": "map"}},
        target={"globalId": target_global_id},
        extension={"schemaRef": "ext.ibrc.navigation_task.v1",
                   "ibrc": {"contractType": "navigation_task", "contract": data}},
    )
    err = envelope.check_task(message)
    if err:
        raise ValueError(err)
    extract_navigation_task(message, config)
    return message
