import http
import json
import os
import uuid

import rclpy
import rclpy.node
from std_msgs.msg import String
from confluent_kafka import Producer


KAFKA_BROKER = "http://10.152.49.150/:19092"   # host run; use kafka:9092 if bridge runs in Docker on same network
KAFKA_TOPIC_FEEDBACK = "agent.feedback"
ROS2_TOPIC_FEEDBACK = "/robot_feedback"


class RosToKafkaBridge(rclpy.node.Node):
    def __init__(self):
        super().__init__("ros_to_kafka_bridge")

        self.producer = Producer({
            "bootstrap.servers": KAFKA_BROKER
        })

        self.subscription = self.create_subscription(
            String,
            ROS2_TOPIC_FEEDBACK,
            self.ros_to_kafka_callback,
            10
        )

        # Toggle for dummy traffic
        self.enable_dummy_messages = True
        self.dummy_robot_id = "husky-01"
        self.dummy_counter = 0

        if self.enable_dummy_messages:
            self.dummy_timer = self.create_timer(60.0, self.send_dummy_message)

        self.get_logger().info(
            f"ROS2 → Kafka bridge started. "
            f"ROS topic='{ROS2_TOPIC_FEEDBACK}', Kafka topic='{KAFKA_TOPIC_FEEDBACK}', "
            f"dummy_messages={'on' if self.enable_dummy_messages else 'off'}"
        )

    def delivery_report(self, err, msg):
        if err is not None:
            self.get_logger().error(f"Kafka delivery failed: {err}")
        else:
            self.get_logger().info(
                f"Sent to Kafka topic '{msg.topic()}' "
                f"[partition {msg.partition()}] at offset {msg.offset()}"
            )

    def send_to_kafka(self, payload: dict):
        try:
            self.producer.produce(
                KAFKA_TOPIC_FEEDBACK,
                json.dumps(payload).encode("utf-8"),
                callback=self.delivery_report
            )
            self.producer.poll(0)
            self.get_logger().info(f"Forwarded to Kafka: {payload}")
        except Exception as e:
            self.get_logger().error(f"Failed to send to Kafka: {e}")

    def ros_to_kafka_callback(self, ros_msg: String):
        raw_data = ros_msg.data

        try:
            payload = json.loads(raw_data)

            required_fields = ["taskId", "status", "guuid", "robotId"]
            missing_fields = [field for field in required_fields if field not in payload]

            if missing_fields:
                self.get_logger().error(
                    f"ROS message missing required fields: {missing_fields}. "
                    f"Received: {raw_data}"
                )
                return

            kafka_message = {
                "taskId": payload["taskId"],
                "status": payload["status"],
                "guuid": payload["guuid"],
                "robotId": payload["robotId"],
            }

            self.send_to_kafka(kafka_message)

        except json.JSONDecodeError:
            self.get_logger().error(f"ROS message is not valid JSON: {raw_data}")
        except Exception as e:
            self.get_logger().error(f"Failed to forward ROS2 message to Kafka: {e}")

    def send_dummy_message(self):
        self.dummy_counter += 1

        dummy_message = {
            "taskId": f"task-{self.dummy_counter}",
            "status": "running",
            "guuid": uuid.uuid4().hex[:16],
            "robotId": self.dummy_robot_id,
        }

        self.send_to_kafka(dummy_message)

    def destroy_node(self):
        try:
            self.producer.flush()
        except Exception as e:
            self.get_logger().error(f"Error while flushing Kafka producer: {e}")

        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = RosToKafkaBridge()

    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


if __name__ == "__main__":
    main()