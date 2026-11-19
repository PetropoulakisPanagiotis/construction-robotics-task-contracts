"""Offline previews and isolated synthetic ROS/Kafka publishing.

The CLI never dispatches physical tasks. Live publication is restricted to
ibrc.test.* Kafka topics and /ibrc_test/* ROS topics.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from .config import coverage, load_config
from .navigation import navigation_to_kafka
from .observations import decode_odometry
from .robot_state import RobotStatePipeline, full_contract_extension


def _namespace(**kwargs):
    return SimpleNamespace(**kwargs)


def fake_odom():
    """Synthetic measurement for serialization tests, not trusted localization."""
    now = datetime.now(timezone.utc)
    stamp = _namespace(sec=int(now.timestamp()), nanosec=now.microsecond * 1000)
    position = _namespace(x=2.5, y=1.2, z=0.0)
    orientation = _namespace(x=0.0, y=0.0, z=0.7071067811865476, w=0.7071067811865476)
    twist = _namespace(linear=_namespace(x=0.1), angular=_namespace(z=0.0))
    return _namespace(header=_namespace(stamp=stamp, frame_id="test_mola_map"),
                      child_frame_id="base_link", pose=_namespace(pose=_namespace(
                          position=position, orientation=orientation)),
                      twist=_namespace(twist=twist))


def _broker_publish(broker: str, topic: str, message: dict):
    if not topic.startswith("ibrc.test."):
        raise ValueError("CLI publication is restricted to ibrc.test.* Kafka topics")
    from confluent_kafka import Producer
    error = []
    delivered = []

    def callback(err, _message):
        if err:
            error.append(str(err))
        else:
            delivered.append(True)

    producer = Producer({"bootstrap.servers": broker, "acks": "all", "enable.idempotence": True})
    producer.produce(topic, key=message["header"]["agentId"],
                     value=json.dumps(message, allow_nan=False).encode("utf-8"), callback=callback)
    remaining = producer.flush(10)
    if error or remaining or not delivered:
        raise RuntimeError(f"Kafka delivery not acknowledged: {error or remaining}")


def _publish_test_odometry(topic: str):
    if not topic.startswith("/ibrc_test/"):
        raise ValueError("ROS test topic must start with /ibrc_test/")
    import rclpy
    from nav_msgs.msg import Odometry
    rclpy.init()
    node = rclpy.create_node("ibrc_contract_test_publisher")
    try:
        publisher = node.create_publisher(Odometry, topic, 10)
        msg = Odometry()
        msg.header.stamp = node.get_clock().now().to_msg()
        msg.header.frame_id = "test_mola_map"
        msg.child_frame_id = "base_link"
        msg.pose.pose.position.x = 2.5
        msg.pose.pose.position.y = 1.2
        msg.pose.pose.orientation.z = 0.7071067811865476
        msg.pose.pose.orientation.w = 0.7071067811865476
        # Permit DDS discovery before publishing a single test sample.
        for _ in range(20):
            if publisher.get_subscription_count():
                break
            rclpy.spin_once(node, timeout_sec=0.1)
        if not publisher.get_subscription_count():
            raise RuntimeError("No ROS test subscribers detected; no sample published")
        publisher.publish(msg)
        rclpy.spin_once(node, timeout_sec=0.1)
    finally:
        node.destroy_node()
        rclpy.shutdown()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    command = parser.add_subparsers(dest="command", required=True)
    command.add_parser("status")
    command.add_parser("state-preview")
    navigation = command.add_parser("task-preview")
    navigation.add_argument("--contract", required=True)
    navigation.add_argument("--target-global-id", required=True)
    publish = command.add_parser("kafka-publish")
    publish.add_argument("--json", required=True, help="A previewed complete Kafka envelope")
    publish.add_argument("--broker", required=True)
    publish.add_argument("--topic", default="ibrc.test.agent.state")
    ros = command.add_parser("ros-publish")
    ros.add_argument("--topic", default="/ibrc_test/odom")
    args = parser.parse_args(argv)
    cfg = load_config(args.config, kafka_agent_id=_agent_id(args.config))
    if args.command == "status":
        result = coverage(cfg)
    elif args.command == "state-preview":
        # No profile registry is required for preview; no accepted snapshot is produced.
        shadow_cfg = {**cfg, "pipelines": {**cfg.get("pipelines", {}),
                      "robot_state": {**cfg["pipelines"]["robot_state"], "mode": "shadow"}}}
        pipeline = RobotStatePipeline(shadow_cfg)
        pipeline.buffer.update("mola_odometry", decode_odometry(fake_odom()))
        state = pipeline.build()
        import envelope
        message = envelope.state_message(
            cfg["robot"]["kafka_agent_id"], "contract-gateway-test",
            extension=full_contract_extension(state))
        result = {"synthetic": True, "accepted": False, "contract": state.to_dict(),
                  "kafkaPreview": message}
    elif args.command == "task-preview":
        from backbone_contracts.models.task import Task
        task = Task.load(args.contract)
        result = navigation_to_kafka(task, cfg, target_global_id=args.target_global_id,
                                     source="contract-gateway-test")
    elif args.command == "kafka-publish":
        with Path(args.json).open(encoding="utf-8") as stream:
            message = json.load(stream)
        import envelope
        error = envelope.check_header(message)
        if error:
            raise ValueError(error)
        _broker_publish(args.broker, args.topic, message)
        result = {"delivered": True, "topic": args.topic}
    elif args.command == "ros-publish":
        _publish_test_odometry(args.topic)
        result = {"published": True, "topic": args.topic}
    else:
        parser.error("Unsupported command")
    print(json.dumps(result, indent=2, allow_nan=False))


def _agent_id(config_path):
    # Load the robot identity for the same strict config check; not a user-controlled override.
    import yaml
    with Path(config_path).open(encoding="utf-8") as stream:
        document = yaml.safe_load(stream)
    return document["robot"]["kafka_agent_id"]


if __name__ == "__main__":
    # Keep the existing upstream envelope helper importable in CLI mode.
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bridge"))
    main()
