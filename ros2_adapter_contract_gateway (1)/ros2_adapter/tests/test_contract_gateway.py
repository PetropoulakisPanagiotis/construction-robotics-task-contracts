"""Offline regression tests; no running ROS, Kafka broker, MinIO or controllers."""
import json
import sys
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "bridge"))
sys.path.insert(0, str(ROOT))

from contract_gateway.cli import fake_odom
from contract_gateway.config import coverage, load_config
from contract_gateway.navigation import extract_navigation_task, navigation_to_kafka
from contract_gateway.observations import (ObservationBuffer, decode_battery_state,
                                               decode_odometry)
from contract_gateway.robot_state import RobotStatePipeline, full_contract_extension
from contract_gateway.runtime import ContractGateway


CONFIG = ROOT / "config" / "husky_contracts.yaml"


@pytest.fixture
def config():
    return load_config(str(CONFIG), kafka_agent_id="husky-01")


def _task():
    from backbone_contracts.models.task import Task
    return Task.from_dict({
        "schema_version": "1.8", "task_id": "nav_test_01", "task_revision": 1,
        "task_type": "navigation", "robot_id": "husky_01",
        "issue_policy_set_id": "issues_test_01",
        "goal_pose": {"frame_id": "lab_f0_map", "position": {"x": 2.5, "y": 1.2, "z": 0.0},
                      "orientation": {"x": 0, "y": 0, "z": 0, "w": 1},
                      "navigation_verification_rule_id": "nav_rule_test"},
        "verification_policy_ref": {"policy_id": "policy_test", "policy_revision": 1},
    })


def test_config_declares_optional_sources(config):
    result = coverage(config)
    assert result["pipelines"] == {"robot_state": "shadow", "navigation_task": "shadow"}
    assert result["sources"]["battery"]["enabled"] is False
    assert "agent.feedback" in result["legacy_passthrough"]


def test_state_unknown_when_only_odom(config):
    pipeline = RobotStatePipeline(config)
    observation = decode_odometry(fake_odom())
    pipeline.buffer.update("mola_odometry", observation)
    state = pipeline.build()
    base = state.mobile_base
    assert base["localization"] == {"status": "UNKNOWN"}
    assert base["velocity"] == {"status": "UNKNOWN"}
    assert base["control_state"] == "UNKNOWN"
    assert "power" not in state.to_dict()
    ext = full_contract_extension(state)
    assert ext["ibrc"]["contract"] == state.to_dict()


def test_multiple_sources_fill_one_contract(config):
    modified = deepcopy(config)
    modified["sources"]["localization_health"]["enabled"] = True
    modified["sources"]["mola_odometry"]["twist_frame_id"] = "base_link"
    pipeline = RobotStatePipeline(modified)
    pipeline.buffer.update("mola_odometry", decode_odometry(fake_odom()))
    pipeline.buffer.update("localization_health", {"status": "DEGRADED"})
    state = pipeline.build()
    assert state.mobile_base["localization"]["status"] == "DEGRADED"
    assert state.mobile_base["localization"]["pose"]["orientation"]["w"] > 0.7
    assert state.mobile_base["velocity"]["status"] == "KNOWN"
    assert state.mobile_base["motion_state"] == "MOVING"


def test_invalid_quaternion_rejected():
    msg = fake_odom()
    msg.pose.pose.orientation.w = 0.0
    with pytest.raises(ValueError, match="normalized"):
        decode_odometry(msg)


def test_battery_conversion_percentage_and_missing(config):
    msg = SimpleNamespace(header=fake_odom().header, percentage=0.76)
    battery = decode_battery_state(msg)
    assert battery["charge_percent"] == 76.0
    with pytest.raises(ValueError):
        decode_battery_state(SimpleNamespace(header=fake_odom().header, percentage=float('nan')))


def test_task_roundtrip_with_full_extension(config):
    from bridge import envelope  # namespace import; same module file as top-level envelope
    task = _task()
    message = navigation_to_kafka(task, config, target_global_id="TEST_OBJECT")
    assert envelope.check_task(message) == ""
    assert extract_navigation_task(message, config).to_dict() == task.to_dict()
    assert message["extension"]["ibrc"]["contract"] == task.to_dict()
    assert message["payload"]["target"]["globalId"] == "TEST_OBJECT"


def test_navigation_disagreement_rejected(config):
    task = _task()
    message = navigation_to_kafka(task, config, target_global_id="TEST_OBJECT")
    message["payload"]["params"]["goal"]["x"] += 1.0
    with pytest.raises(ValueError, match="disagrees"):
        extract_navigation_task(message, config)


def test_navigation_missing_contract_rejected(config):
    task = _task()
    message = navigation_to_kafka(task, config, target_global_id="TEST_OBJECT")
    del message["extension"]
    with pytest.raises(ValueError, match="complete"):
        extract_navigation_task(message, config)


def test_shadow_preserves_legacy_publish_and_navigation(config):
    logs = []
    runtime = ContractGateway(str(CONFIG), agent_id="husky-01",
                                  pose_topic="/a200_1044/mola/lidar_odometry/pose",
                                  pose_msg_type="odometry", log=logs.append)
    task = _task()
    message = navigation_to_kafka(task, config, target_global_id="TEST_OBJECT")
    assert runtime.preflight_task(message) == ""
    del message["extension"]
    assert runtime.preflight_task(message) == ""  # warn, no execution behavior change
    assert any("shadow check" in line for line in logs)

    class FakeCore:
        def publish_state(self, **kwargs):
            return kwargs

    result = runtime.publish_state(FakeCore(), pose={"x": 1, "y": 2, "z": 0, "yaw": 0, "frame": "map"})
    assert result["pose"]["x"] == 1
    assert "extension" not in result


def test_enforce_refuses_restart_and_missing_admission(config):
    runtime = ContractGateway(str(CONFIG), agent_id="husky-01",
                                  pose_topic="/a200_1044/mola/lidar_odometry/pose",
                                  pose_msg_type="odometry", log=lambda _: None)
    runtime.navigation_mode = "enforce"  # simulate a future admitted integration
    message = navigation_to_kafka(_task(), config, target_global_id="TEST_OBJECT")
    assert "unavailable" in runtime.preflight_task(message)
    runtime.admission_check = lambda _: ""
    assert runtime.preflight_task(message) == ""
    assert "Restarted navigation" in runtime.preflight_task(message, resume=True)


def test_registered_snapshot_persistence_and_sequence(tmp_path, config):
    from backbone_contracts.storage.profile_repository import ProfileRepository
    from backbone_contracts.state.service import RobotStateService

    profile = {
        "context_version": "1.2", "kind": "ROBOT_STATE_PROFILE_CONTEXT",
        "robot_id": "husky_01", "profile_revision": "config_02",
        "subsystems": {"mobile_base": True, "manipulators": [], "grippers": []},
        "dynamic_mounts": [],
        "power_sources": [{"power_id": "base_battery", "supply_type": "BATTERY"}],
    }
    ProfileRepository(tmp_path).register_revision(profile)
    cfg = deepcopy(config)
    cfg["pipelines"]["robot_state"].update({"mode": "contract", "registry_root": str(tmp_path)})
    pipeline = RobotStatePipeline(cfg)
    first = pipeline.accept()
    second = pipeline.accept()
    assert (first.sequence, second.sequence) == (1, 2)
    current = RobotStateService.for_registered_robot(tmp_path, "husky_01").current()
    assert current.sequence == 2
    assert current.mobile_base["localization"]["status"] == "UNKNOWN"


def test_agent_core_preflight_before_received_ack_and_replay(monkeypatch, config):
    import importlib
    import types
    module = types.ModuleType("confluent_kafka")
    module.Consumer = object
    module.Producer = object
    monkeypatch.setitem(sys.modules, "confluent_kafka", module)
    sys.modules.pop("agent_core", None)
    from agent_core import AgentCore, CoreConfig

    class FakeProducer:
        def __init__(self):
            self.messages = []

        def produce(self, topic, **kw):
            self.messages.append((topic, json.loads(kw["value"])))
            callback = kw.get("callback")
            if callback:
                callback(None, None)

        def poll(self, timeout):
            return 0

        def flush(self, timeout):
            return 0

    class FakeConsumer:
        def close(self):
            pass

    publisher = FakeProducer()
    executed = []
    cfg = CoreConfig(robot_id="husky-01", broker="test:9092", source="test", state_dir="")
    core = AgentCore(cfg, execute=lambda task, meta: executed.append(meta),
                     producer=publisher, consumer=FakeConsumer(), log=lambda _: None,
                     preflight_task=lambda task, resume=False: "PRECHECK_NOT_MET" if not resume else "NO_REPLAY")
    task = navigation_to_kafka(_task(), config, target_global_id="TEST_OBJECT")
    core.handle_task(json.dumps(task).encode("utf-8"))
    assert not executed
    assert not core.in_flight
    assert core.counts["contractRejected"] == 1
    assert publisher.messages[-1][1]["payload"]["status"] == "failed"
    assert publisher.messages[-1][1]["payload"]["errorCode"] == "CONTRACT_REJECTED"
    # Accepted before a restart: preflight prevents automatic replay.
    publisher.messages.clear()
    core.preflight_task = lambda task, resume=False: "NO_REPLAY" if resume else ""
    task2 = navigation_to_kafka(_task(), config, target_global_id="TEST_OBJECT")
    core.handle_task(json.dumps(task2).encode("utf-8"))
    assert len(executed) == 1
    core.resume_pending()
    assert len(executed) == 1
    assert core.counts["contractReplayRejected"] == 1
    assert publisher.messages[-1][1]["payload"]["errorCode"] == "REVALIDATION_REQUIRED"


def test_legacy_pose_projection_uses_configured_transform(config):
    import protocol
    from contract_gateway.robot_state import check_legacy_state_projection
    modified = deepcopy(config)
    modified["sources"]["localization_health"]["enabled"] = True
    pipeline = RobotStatePipeline(modified)
    pipeline.buffer.update("mola_odometry", decode_odometry(fake_odom()))
    pipeline.buffer.update("localization_health", {"status": "DEGRADED"})
    state = pipeline.build()
    raw = state.mobile_base["localization"]["pose"]
    q = raw["orientation"]
    yaw = protocol.yaw_from_quaternion(q["x"], q["y"], q["z"], q["w"])
    transform = protocol.MapTransform.from_degrees(0.81, 2.72, 0, 0)
    expected = transform.to_lab({"x": raw["position"]["x_m"],
                                 "y": raw["position"]["y_m"],
                                 "z": raw["position"]["z_m"], "yaw": yaw})
    expected["frame"] = "map"
    assert check_legacy_state_projection(state, expected, transform=transform, shared_frame="map") == expected
    with pytest.raises(ValueError, match="position disagrees"):
        check_legacy_state_projection(state, {**expected, "x": expected["x"] + 0.1},
                                      transform=transform, shared_frame="map")


def test_stale_odometry_keeps_unknown_localization(config):
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    pipeline = RobotStatePipeline(config)
    odom = decode_odometry(fake_odom())
    pipeline.buffer.update("mola_odometry", odom, received_at=now - timedelta(seconds=10))
    state = pipeline.build(now=now)
    assert state.mobile_base["velocity"]["status"] == "UNKNOWN"
    assert state.mobile_base["localization"]["status"] == "UNKNOWN"


def test_disabled_optional_source_mapping_does_not_require_new_schema(config):
    modified = deepcopy(config)
    modified["sources"]["battery"].update({"enabled": True, "power_id": "base_battery"})
    pipeline = RobotStatePipeline(modified)
    msg = SimpleNamespace(header=fake_odom().header, percentage=0.76)
    pipeline.buffer.update("battery", decode_battery_state(msg))
    document = pipeline.build().to_dict()
    assert document["power"]["status"] == "UNKNOWN"
    assert document["power"]["sources"][0]["charge_percent"] == 76.0
