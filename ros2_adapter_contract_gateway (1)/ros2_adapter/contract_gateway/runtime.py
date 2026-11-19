"""Small optional integration boundary; the existing AgentCore remains the Kafka owner."""
from __future__ import annotations

import collections
import time

from .config import load_config, mode
from .navigation import extract_navigation_task
from .observations import (ObservationBuffer, decode_battery_state,
                           decode_localization_health, decode_odometry)
from .robot_state import (RobotStatePipeline, full_contract_extension,
                          check_legacy_state_projection)


class ContractGateway:
    def __init__(self, config_path: str, *, agent_id: str, pose_topic: str,
                 pose_msg_type: str, log, admission_check=None):
        self.config = load_config(config_path, kafka_agent_id=agent_id)
        self.log = log
        self.admission_check = admission_check
        self.counts = collections.Counter()
        self.last_warnings = {}
        self.buffer = ObservationBuffer()
        self.state_mode = mode(self.config, "robot_state")
        self.navigation_mode = mode(self.config, "navigation_task")
        if self.navigation_mode == "enforce" and admission_check is None:
            raise RuntimeError("Navigation enforce requires a verified runtime admission callback")
        self.state_pipeline = None
        if self.state_mode != "off":
            source = self.config.get("sources", {}).get("mola_odometry", {})
            if source.get("enabled") and (source.get("topic") != pose_topic or
                                           pose_msg_type != "odometry" or
                                           source.get("ros_type") != "nav_msgs/msg/Odometry"):
                raise ValueError("Contract odometry source must match the existing bridge POSE_TOPIC/type")
            self.state_pipeline = RobotStatePipeline(self.config, buffer=self.buffer)
        self.log(f"Contract gateway: RobotState={self.state_mode}, NavigationTask={self.navigation_mode}; "
                 "other Kafka paths remain unchanged (no contract extension)")
        self.log("[CONTRACT] Passthrough only: agent.feedback, agent.command, agent.safety, "
                 "sensor.data and sensor.input; no contract mapping installed")

    def warn(self, key, message, *, interval_s=30.0):
        now = time.monotonic()
        if now - self.last_warnings.get(key, -float("inf")) >= interval_s:
            self.log(f"[CONTRACT WARNING] {message}")
            self.last_warnings[key] = now

    def observe_odometry(self, msg):
        source = self.config.get("sources", {}).get("mola_odometry", {})
        if self.state_pipeline is None or not source.get("enabled"):
            return
        try:
            self.buffer.update("mola_odometry", decode_odometry(msg))
            self.counts["odometry"] += 1
        except (ValueError, TypeError, AttributeError) as exc:
            self.counts["odometry_invalid"] += 1
            self.warn("odometry", str(exc))

    def setup_extra_sources(self, node):
        """Only add opt-in sources; do not subscribe twice to the existing pose topic."""
        if self.state_pipeline is None:
            return
        for name, decoder, ros_type in (
            ("battery", decode_battery_state, "sensor_msgs/msg/BatteryState"),
            ("localization_health", decode_localization_health, "std_msgs/msg/String"),
        ):
            source = self.config.get("sources", {}).get(name, {})
            if not source.get("enabled"):
                continue
            if source.get("ros_type") != ros_type:
                raise ValueError(f"Unsupported ROS message type for {name}")
            if name == "battery":
                from sensor_msgs.msg import BatteryState
                cls = BatteryState
            else:
                from std_msgs.msg import String
                cls = String

            def on_message(msg, name=name, decoder=decoder):
                try:
                    self.buffer.update(name, decoder(msg))
                    self.counts[name] += 1
                except (ValueError, TypeError, AttributeError) as exc:
                    self.counts[f"{name}_invalid"] += 1
                    self.warn(name, str(exc))

            node.create_subscription(cls, source["topic"], on_message, 10)
            self.log(f"[CONTRACT] {name}: {source['topic']} ({ros_type})")

    def publish_state(self, core, *, pose=None, joint_state=None,
                      transform=None, shared_frame="map"):
        """Preserve legacy state when disabled/shadow; never publish unvalidated extension."""
        if self.state_pipeline is None:
            return core.publish_state(pose=pose, joint_state=joint_state)
        if self.state_mode == "shadow":
            try:
                self.state_pipeline.build()
                self.counts["state_shadow_valid"] += 1
            except Exception as exc:
                self.counts["state_shadow_invalid"] += 1
                self.warn("state_shadow", f"RobotState shadow validation: {exc}")
            return core.publish_state(pose=pose, joint_state=joint_state)
        try:
            candidate = self.state_pipeline.build()
            # A configured transform is checked arithmetically, not asserted calibrated.
            projection = check_legacy_state_projection(
                candidate, pose, transform=transform, shared_frame=shared_frame)
            accepted = self.state_pipeline.accept(candidate)
            self.counts["state_accepted"] += 1
            return core.publish_state(pose=projection, joint_state=joint_state,
                                      extension=full_contract_extension(accepted))
        except Exception as exc:
            self.counts["state_rejected"] += 1
            self.warn("state_accept", f"RobotState not accepted; legacy state only: {exc}")
            return core.publish_state(pose=pose, joint_state=joint_state)

    def preflight_task(self, task: dict, *, resume: bool = False) -> str:
        """Return error or ''; shadow only reports, enforced mode fails closed."""
        if task.get("payload", {}).get("taskType") != "navigation" or self.navigation_mode == "off":
            return ""
        try:
            document = extract_navigation_task(task, self.config)
            self.counts["navigation_valid"] += 1
        except Exception as exc:
            self.counts["navigation_invalid"] += 1
            if self.navigation_mode == "shadow":
                self.warn("navigation", f"NavigationTask shadow check: {exc}")
                return ""
            return f"Navigation contract invalid: {exc}"
        if self.navigation_mode == "shadow":
            return ""
        if resume:
            return "Restarted navigation requires fresh admission; automatic replay blocked"
        if self.admission_check is None:
            return "Runtime admission provider unavailable (schema validity does not authorize navigation)"
        try:
            return self.admission_check(document) or ""
        except Exception as exc:
            return f"Runtime admission failed: {exc}"

    def diagnostics(self) -> dict:
        return {"stateMode": self.state_mode, "navigationMode": self.navigation_mode,
                "counts": dict(self.counts)}
