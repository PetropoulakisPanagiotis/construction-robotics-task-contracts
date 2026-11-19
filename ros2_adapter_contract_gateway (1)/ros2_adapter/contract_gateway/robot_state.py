"""Assemble and publish schema-valid RobotState snapshots from ROS observations.

No ROS or Kafka dependency. Raw odometry is never itself localization health.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone

from .observations import ObservationBuffer
from .config import DECODER_OUTPUTS


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class RobotStatePipeline:
    """Contract-aware state assembly; registered acceptance is explicit."""

    def __init__(self, config: dict, *, buffer: ObservationBuffer | None = None):
        self.config = config
        self.buffer = buffer or ObservationBuffer()
        self.robot_id = config["robot"]["robot_id"]
        self.state_cfg = config.get("pipelines", {}).get("robot_state", {})
        self.sequence = 0
        self.service = None
        if self.state_cfg.get("mode") == "contract":
            from backbone_contracts.state.service import RobotStateService
            self.service = RobotStateService.for_registered_robot(
                self.state_cfg["registry_root"], self.robot_id)
            previous = self.service.current()
            self.sequence = previous.sequence if previous else 0

    def _source(self, name: str, now: datetime) -> dict | None:
        source = self.config.get("sources", {}).get(name, {})
        if not source.get("enabled"):
            return None
        return self.buffer.get(name, float(source.get("max_age_s", 2.0)), now=now)

    def _maps_to(self, source_name: str, field: str) -> bool:
        source = self.config.get("sources", {}).get(source_name, {})
        return field in source.get("outputs", DECODER_OUTPUTS.get(source.get("decoder"), set()))

    def assemble(self, *, now: datetime | None = None) -> dict:
        now = now or datetime.now(timezone.utc)
        odom = self._source("mola_odometry", now)
        health = self._source("localization_health", now)
        battery = self._source("battery", now)
        base = {
            "motion_state": "UNKNOWN",
            "localization": {"status": "UNKNOWN"},
            "velocity": {"status": "UNKNOWN"},
            "control_state": "UNKNOWN",
        }
        if health and self._maps_to("localization_health", "subsystems.mobile_base.localization.status"):
            status = health["status"]
            if status in ("LOST", "UNKNOWN"):
                base["localization"] = {"status": status}
            elif (odom and odom.get("observed_at") and odom["frame_id"] and
                  self._maps_to("mola_odometry", "subsystems.mobile_base.localization.pose")):
                # An independent, explicitly configured health source must support this status.
                base["localization"] = {
                    "status": status,
                    "frame_id": odom["frame_id"],
                    "observed_at": odom["observed_at"],
                    "pose": {"position": odom["position"], "orientation": odom["orientation"]},
                }
        if (odom and odom.get("observed_at") and
                self._maps_to("mola_odometry", "subsystems.mobile_base.velocity")):
            expected = self.config.get("sources", {}).get("mola_odometry", {}).get("twist_frame_id")
            if expected and odom["twist_frame_id"] == expected:
                twist = odom["twist"]
                base["velocity"] = {"status": "KNOWN", "observed_at": odom["observed_at"], **twist}
                if math.hypot(twist["linear_x_mps"], twist["angular_z_radps"]) > 0.02:
                    base["motion_state"] = "MOVING"
                # Near-zero odometry is NOT sufficient evidence for STOPPED.
        document = {
            "schema_version": "2.12",
            "robot_id": self.robot_id,
            "profile_revision": self.state_cfg["profile_revision"],
            "sequence": self.sequence + 1,
            "timestamp": now.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "operational_state": "UNKNOWN",
            "subsystems": {"mobile_base": base},
            "faults": {"status": "UNKNOWN"},
        }
        if (battery and battery.get("observed_at") and
                self._maps_to("battery", "power")):
            source = self.config["sources"]["battery"]
            if source.get("power_id"):
                document["power"] = {
                    "status": "UNKNOWN",
                    "sources": [{"power_id": source["power_id"], "supply_type": "BATTERY",
                                 "status": "UNKNOWN", "observed_at": battery["observed_at"],
                                 "charge_percent": battery["charge_percent"]}],
                }
        return document

    def build(self, *, now: datetime | None = None):
        """Build and schema-check an unregistered preview (not physical evidence)."""
        from backbone_contracts.models.robot_state import RobotState
        return RobotState.from_dict(self.assemble(now=now))

    def accept(self, candidate=None, *, now: datetime | None = None):
        """Commit to registered, ordered storage; never fabricate a profile revision."""
        if self.service is None:
            raise RuntimeError("Registered acceptance requires robot_state mode=contract")
        candidate = candidate if candidate is not None else self.build(now=now)
        accepted = self.service.accept(candidate)
        self.sequence = accepted.sequence
        return accepted


def full_contract_extension(state) -> dict:
    """The entire accepted JSON; extension registration is a separate deployment task."""
    return {"schemaRef": "ext.ibrc.robot_state.v1",
            "ibrc": {"contractType": "robot_state", "contract": state.to_dict()}}


def check_legacy_state_projection(state, legacy_pose, *, transform=None, shared_frame="map"):
    """Check arithmetic consistency with the existing adapter's legacy pose projection.

    This does NOT establish that a configured map registration is calibrated.
    """
    localization = state.mobile_base["localization"]
    if "pose" not in localization:
        return None  # canonical localization UNKNOWN/LOST: do not publish a legacy pose
    if legacy_pose is None:
        raise ValueError("Accepted localization has a pose but legacy projection is unavailable")
    q = localization["pose"]["orientation"]
    x, y, z, w = (q[k] for k in ("x", "y", "z", "w"))
    pose = localization["pose"]["position"]
    expected = {
        "x": pose["x_m"], "y": pose["y_m"], "z": pose["z_m"],
        "yaw": math.atan2(2.0 * (w*z + x*y), 1.0 - 2.0 * (y*y + z*z)),
    }
    frame = localization["frame_id"]
    if transform is not None:
        expected = transform.to_lab(expected)
        frame = shared_frame
    if legacy_pose.get("frame") != frame:
        raise ValueError("Kafka pose frame disagrees with accepted RobotState projection")
    if any(abs(expected[axis] - legacy_pose[axis]) > 1e-4 for axis in ("x", "y", "z")):
        raise ValueError("Kafka position disagrees with accepted RobotState projection")
    if abs(math.remainder(expected["yaw"] - legacy_pose["yaw"], math.tau)) > 1e-4:
        raise ValueError("Kafka yaw disagrees with accepted RobotState projection")
    return legacy_pose
