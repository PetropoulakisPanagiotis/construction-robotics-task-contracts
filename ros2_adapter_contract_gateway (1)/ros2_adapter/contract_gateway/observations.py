"""ROS message decoders and a synchronized, bounded latest-observation buffer."""
from __future__ import annotations

import math
import threading
from copy import deepcopy
from datetime import datetime, timezone


def to_timestamp(stamp) -> str | None:
    """Convert a nonzero ROS Unix-epoch timestamp; zero/sim epochs are not UTC."""
    sec = getattr(stamp, "sec", None)
    nanosec = getattr(stamp, "nanosec", None)
    if not isinstance(sec, int) or not isinstance(nanosec, int) or sec < 946684800:
        return None
    if nanosec < 0 or nanosec >= 1_000_000_000:
        return None
    try:
        return datetime.fromtimestamp(sec + nanosec / 1e9, timezone.utc).isoformat().replace("+00:00", "Z")
    except (OverflowError, OSError, ValueError):
        return None


def decode_odometry(msg) -> dict:
    """Preserve odometry pose and twist in their native frames, without health claims."""
    p = msg.pose.pose.position
    q = msg.pose.pose.orientation
    t = msg.twist.twist
    values = (p.x, p.y, p.z, q.x, q.y, q.z, q.w, t.linear.x, t.angular.z)
    if not all(isinstance(v, (float, int)) and not isinstance(v, bool) and math.isfinite(v) for v in values):
        raise ValueError("Odometry contains non-finite values")
    norm = math.sqrt(sum(v * v for v in (q.x, q.y, q.z, q.w)))
    if abs(norm - 1.0) > 0.01:
        raise ValueError("Odometry quaternion is not normalized")
    return {
        "observed_at": to_timestamp(msg.header.stamp),
        "frame_id": str(msg.header.frame_id or "").lstrip("/"),
        "twist_frame_id": str(msg.child_frame_id or "").lstrip("/"),
        "position": {"x_m": float(p.x), "y_m": float(p.y), "z_m": float(p.z)},
        "orientation": {"x": float(q.x), "y": float(q.y), "z": float(q.z), "w": float(q.w)},
        "twist": {"linear_x_mps": float(t.linear.x), "angular_z_radps": float(t.angular.z)},
    }


def decode_battery_state(msg) -> dict:
    """BatteryState.percentage is a fraction, not a percentage."""
    stamp = to_timestamp(msg.header.stamp)
    value = float(msg.percentage)
    if not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise ValueError("Battery fraction is unavailable or outside [0,1]")
    return {"observed_at": stamp, "charge_percent": round(value * 100.0, 2)}


def decode_localization_health(msg) -> dict:
    """Only decode a deliberately configured estimator-health source."""
    status = str(msg.data or "").strip().upper()
    if status not in {"OK", "DEGRADED", "LOST", "UNKNOWN"}:
        raise ValueError("Unexpected localization-health status")
    return {"status": status}


class ObservationBuffer:
    """Latest per-source observation; rejects timestamp regression and stale data."""

    def __init__(self):
        self._lock = threading.Lock()
        self._items = {}

    def update(self, name: str, observation: dict, *, received_at: datetime | None = None):
        now = received_at or datetime.now(timezone.utc)
        with self._lock:
            old = self._items.get(name)
            timestamp = observation.get("observed_at")
            if old and timestamp and old[0].get("observed_at") and timestamp < old[0]["observed_at"]:
                return False
            self._items[name] = (deepcopy(observation), now)
        return True

    def get(self, name: str, max_age_s: float, *, now: datetime | None = None) -> dict | None:
        current = now or datetime.now(timezone.utc)
        with self._lock:
            item = self._items.get(name)
            if item is None:
                return None
            data, receipt = item
            if (current - receipt).total_seconds() > max_age_s or receipt > current:
                return None
            if data.get("observed_at"):
                try:
                    observed = datetime.fromisoformat(data["observed_at"].replace("Z", "+00:00"))
                    if abs((current - observed).total_seconds()) > max_age_s:
                        return None
                except ValueError:
                    return None
            return deepcopy(data)
