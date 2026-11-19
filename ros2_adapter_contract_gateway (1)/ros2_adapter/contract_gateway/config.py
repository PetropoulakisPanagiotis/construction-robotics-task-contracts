"""Validated, robot-specific selection of existing contract mapping functions."""
from __future__ import annotations

from pathlib import Path

VALID_MODES = {
    "robot_state": {"off", "shadow", "contract"},
    "navigation_task": {"off", "shadow", "enforce"},
}
VALID_DECODERS = {"odometry", "battery_state", "localization_health"}
KNOWN_SOURCES = {"mola_odometry", "battery", "localization_health"}
LEGACY_ROUTES = ("agent.feedback", "agent.command", "agent.safety", "sensor.data", "sensor.input")
# Allowed contract-field outputs. Decoders are named functions, never arbitrary YAML code.
DECODER_OUTPUTS = {
    "odometry": {"subsystems.mobile_base.localization.pose", "subsystems.mobile_base.velocity"},
    "localization_health": {"subsystems.mobile_base.localization.status"},
    "battery_state": {"power"},
}


def load_config(path: str, *, kafka_agent_id: str) -> dict:
    """Load an explicit configuration; do not execute arbitrary YAML functions."""
    try:
        import yaml
    except ImportError as exc:
        raise RuntimeError("Contract integration requires PyYAML") from exc

    with Path(path).open(encoding="utf-8") as stream:
        cfg = yaml.safe_load(stream)
    if not isinstance(cfg, dict):
        raise ValueError("Contract configuration must be an object")
    robot = cfg.get("robot")
    if not isinstance(robot, dict) or not robot.get("robot_id"):
        raise ValueError("robot.robot_id is required")
    if robot.get("kafka_agent_id") != kafka_agent_id:
        raise ValueError("Contract configuration kafka_agent_id does not match ROBOT_ID")
    if robot["robot_id"] == kafka_agent_id and robot.get("require_id_mapping", False):
        raise ValueError("Expected an explicit contract-to-Kafka robot ID mapping")

    pipelines = cfg.get("pipelines", {})
    if not isinstance(pipelines, dict):
        raise ValueError("pipelines must be an object")
    for name, allowed in VALID_MODES.items():
        entry = pipelines.get(name, {"mode": "off"})
        if not isinstance(entry, dict) or entry.get("mode", "off") not in allowed:
            raise ValueError(f"Invalid mode for {name}; expected {sorted(allowed)}")
    sources = cfg.get("sources", {})
    if not isinstance(sources, dict):
        raise ValueError("sources must be an object")
    for name, entry in sources.items():
        if name not in KNOWN_SOURCES:
            raise ValueError(f"No registered source handler for {name}")
        if not isinstance(entry, dict) or entry.get("decoder") not in VALID_DECODERS:
            raise ValueError(f"Unknown decoder for source {name}")
        if entry.get("enabled") and (not entry.get("topic") or not entry.get("ros_type")):
            raise ValueError(f"Enabled source {name} requires topic and ros_type")
        if entry.get("max_age_s", 2.0) <= 0:
            raise ValueError(f"Source {name} max_age_s must be positive")
        outputs = entry.get("outputs", sorted(DECODER_OUTPUTS[entry["decoder"]]))
        if not isinstance(outputs, list) or not outputs or not set(outputs).issubset(
                DECODER_OUTPUTS[entry["decoder"]]):
            raise ValueError(f"Unsupported contract output field for source {name}")
    state = pipelines.get("robot_state", {})
    if state.get("mode", "off") != "off" and not state.get("profile_revision"):
        raise ValueError("RobotState requires an explicit profile_revision")
    if state.get("mode") == "contract" and not state.get("registry_root"):
        raise ValueError("Contract state publishing requires a registered profile registry_root")
    legacy = cfg.get("legacy_routes", {})
    if not isinstance(legacy, dict) or set(legacy) - set(LEGACY_ROUTES):
        raise ValueError("Unknown legacy_routes entry")
    if any(value != "passthrough" for value in legacy.values()):
        raise ValueError("Legacy routes can only be declared passthrough; adapter behavior is unchanged")
    return cfg


def mode(config: dict, name: str) -> str:
    return config.get("pipelines", {}).get(name, {}).get("mode", "off")


def coverage(config: dict) -> dict:
    """Configuration coverage, not runtime evidence of sensor health."""
    return {
        "robot": config["robot"]["robot_id"],
        "pipelines": {name: mode(config, name) for name in VALID_MODES},
        "sources": {
            name: {"enabled": bool(source.get("enabled")),
                   "decoder": source.get("decoder"), "topic": source.get("topic"),
                   "outputs": source.get("outputs", sorted(DECODER_OUTPUTS[source["decoder"]]))}
            for name, source in config.get("sources", {}).items()
        },
        "legacy_passthrough": list(LEGACY_ROUTES),
        "contract_not_integrated": ["feedback", "commands", "safety", "sensor_evidence",
                                    "transport", "inspection"],
    }
