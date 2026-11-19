import json
import os

import rclpy
import rclpy.node
from std_msgs.msg import String
from confluent_kafka import Producer


KAFKA_BROKER = os.environ.get("KAFKA_BROKER") or f"{os.environ.get('HOST_ADDRESS', 'localhost')}:{os.environ.get('KAFKA_PORT', '19092')}"
KAFKA_TOPIC_FEEDBACK = "agent.feedback"
ROS2_TOPIC_FEEDBACK = "/robot_feedback"


class RosToKafkaBridge(rclpy.node.Node):
    def __init__(self):
        super().__init__("ros_to_kafka_bridge")

        # Kafka producer
        self.producer = Producer({
            "bootstrap.servers": KAFKA_BROKER
        })

        # ROS2 subscriber
        self.subscription = self.create_subscription(
            String,
            ROS2_TOPIC_FEEDBACK,
            self.ros_to_kafka_callback,
            10
        )

        self.get_logger().info(
            f"ROS2 → Kafka bridge started. "
            f"Listening on ROS2 topic '{ROS2_TOPIC_FEEDBACK}' "
            f"and forwarding to Kafka topic '{KAFKA_TOPIC_FEEDBACK}'."
        )

    def delivery_report(self, err, msg):
        if err is not None:
            self.get_logger().error(f"Kafka delivery failed: {err}")
        else:
            self.get_logger().info(
                f"Sent to Kafka topic '{msg.topic()}' "
                f"[partition {msg.partition()}] at offset {msg.offset()}"
            )

    def ros_to_kafka_callback(self, ros_msg: String):
        raw_data = ros_msg.data

        try:
            # Erwartet, dass die ROS2-Message JSON als String enthält
            payload = json.loads(raw_data)

            # Pflichtfelder prüfen
            required_fields = ["taskId", "status", "guuid", "robotId"]
            missing_fields = [field for field in required_fields if field not in payload]

            if missing_fields:
                self.get_logger().error(
                    f"ROS message missing required fields: {missing_fields}. "
                    f"Received: {raw_data}"
                )
                return

            # Optional: nur die relevanten Felder in Kafka schreiben
            kafka_message = {
                "taskId": payload["taskId"],
                "status": payload["status"],
                "guuid": payload["guuid"],
                "robotId": payload["robotId"],
            }

            self.producer.produce(
                KAFKA_TOPIC_FEEDBACK,
                json.dumps(kafka_message).encode("utf-8"),
                callback=self.delivery_report
            )
            self.producer.poll(0)

            self.get_logger().info(f"Forwarded ROS2 message to Kafka: {kafka_message}")

        except json.JSONDecodeError:
            self.get_logger().error(
                f"ROS message is not valid JSON: {raw_data}"
            )
        except Exception as e:
            self.get_logger().error(f"Failed to forward ROS2 message to Kafka: {e}")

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