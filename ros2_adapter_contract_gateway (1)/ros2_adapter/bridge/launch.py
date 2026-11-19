"""Start the shared Kafka <-> ROS 2 bridge with a robot's default settings.

Used by the robot wrappers (crane/kafka_ros2_bridge-crane.py,
huskey/kafka_ros2_bridge-huskey.py). Environment variables always win over the
defaults, so every option of kafka_ros2_bridge.py / agent_core.py can still be set.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def run(defaults: dict):
    for key, value in defaults.items():
        os.environ.setdefault(key, value)
    # Older setups export the robots' MinIO account under these names.
    if os.environ.get("MINIO_ROBOT_USER"):
        os.environ.setdefault("MINIO_ACCESS_KEY", os.environ["MINIO_ROBOT_USER"])
    if os.environ.get("MINIO_ROBOT_PASSWORD"):
        os.environ.setdefault("MINIO_SECRET_KEY", os.environ["MINIO_ROBOT_PASSWORD"])

    try:
        with open(os.path.join(HERE, "VERSION"), encoding="utf-8") as f:
            print(f"[bridge] {f.readline().strip()}")
    except FileNotFoundError:
        print("[bridge] bridge/VERSION missing - run ./sync_bridge.sh")
    print(f"[bridge] ROBOT_ID={os.environ['ROBOT_ID']} (must equal the agent id in the "
          f"Agent Registry / fleet, otherwise the viewer shows a 'not in project' agent)")

    sys.path.insert(0, HERE)
    import kafka_ros2_bridge
    kafka_ros2_bridge.main()
