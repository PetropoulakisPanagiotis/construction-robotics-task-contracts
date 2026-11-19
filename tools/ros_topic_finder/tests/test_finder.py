"""Self-contained tests; no ROS installation, robot, or model download required."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from ros_topic_finder.app import TopicService
from ros_topic_finder.discovery import DiscoveryError, discover_topics, parse_topic_list
from ros_topic_finder.introspection import build_catalog, inspect_message, nested_message_type
from ros_topic_finder.search import search_catalog


FIELDS = {
    "nav_msgs/msg/Odometry": {
        "header": "std_msgs/Header", "child_frame_id": "string",
        "pose": "geometry_msgs/PoseWithCovariance",
        "twist": "geometry_msgs/TwistWithCovariance",
    },
    "std_msgs/msg/Header": {"stamp": "builtin_interfaces/Time", "frame_id": "string"},
    "builtin_interfaces/msg/Time": {"sec": "int32", "nanosec": "uint32"},
    "geometry_msgs/msg/PoseWithCovariance": {
        "pose": "geometry_msgs/Pose", "covariance": "double[36]",
    },
    "geometry_msgs/msg/Pose": {
        "position": "geometry_msgs/Point", "orientation": "geometry_msgs/Quaternion",
    },
    "geometry_msgs/msg/Point": {"x": "double", "y": "double", "z": "double"},
    "geometry_msgs/msg/Quaternion": {
        "x": "double", "y": "double", "z": "double", "w": "double",
    },
    "geometry_msgs/msg/TwistWithCovariance": {
        "twist": "geometry_msgs/Twist", "covariance": "double[36]",
    },
    "geometry_msgs/msg/Twist": {
        "linear": "geometry_msgs/Vector3", "angular": "geometry_msgs/Vector3",
    },
    "geometry_msgs/msg/Vector3": {"x": "double", "y": "double", "z": "double"},
    "geometry_msgs/msg/PoseWithCovarianceStamped": {
        "header": "std_msgs/Header", "pose": "geometry_msgs/PoseWithCovariance",
    },
    "example_interfaces/msg/PayloadInfo": {
        "header": "std_msgs/Header", "estimate": "nav_msgs/msg/Odometry",
        "detections": "sequence<geometry_msgs/msg/Pose, 8>",
        "status": "string",
    },
}

TOPICS = {
    "/demo/amcl_pose": ["geometry_msgs/msg/PoseWithCovarianceStamped"],
    "/demo/cmd_vel": ["geometry_msgs/msg/Twist"],
    "/demo/odom": ["nav_msgs/msg/Odometry"],
    "/demo/payload": ["example_interfaces/msg/PayloadInfo"],
    "/demo/missing": ["custom_msgs/msg/NotInstalled"],
}


class RosFinderTests(unittest.TestCase):
    def setUp(self):
        patcher = patch(
            "ros_topic_finder.introspection._load_fields",
            side_effect=lambda name: FIELDS[name],
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.catalog = build_catalog(TOPICS)

    def test_cli_parsing_multiple_types_and_duplicates(self):
        raw = (
            "/a [geometry_msgs/msg/Twist]\n"
            "/a [nav_msgs/msg/Odometry]\n"
            "/b [std_msgs/msg/String, std_msgs/msg/Bool]\n"
            "NOT A TOPIC\n"
        )
        parsed = parse_topic_list(raw)
        self.assertEqual(len(parsed), 2)
        self.assertEqual(len(parsed["/a"]), 2)
        self.assertEqual(len(parsed["/b"]), 2)

    def test_ros_command_no_shell_and_timeout(self):
        class Result:
            returncode = 0
            stdout = "/odom [nav_msgs/msg/Odometry]\n"
            stderr = ""
        with patch("ros_topic_finder.discovery.subprocess.run", return_value=Result()) as call:
            found = discover_topics(hidden=True, timeout=5)
            self.assertEqual(found["/odom"], ["nav_msgs/msg/Odometry"])
            self.assertFalse(call.call_args.kwargs["shell"] if "shell" in call.call_args.kwargs else False)
            self.assertIn("--include-hidden-topics", call.call_args.args[0])
            self.assertEqual(call.call_args.kwargs["timeout"], 5)

    def test_nested_types_and_arrays(self):
        self.assertEqual(nested_message_type("sequence<geometry_msgs/msg/Pose, 8>"), "geometry_msgs/msg/Pose")
        self.assertIsNone(nested_message_type("double[36]"))
        fields = inspect_message("example_interfaces/msg/PayloadInfo")["fields"]
        paths = {field["path"] for field in fields}
        self.assertIn("estimate.twist.twist.angular.z", paths)
        self.assertIn("detections[].position.x", paths)

    def test_pose_covariance_specific_paths(self):
        results = search_catalog(self.catalog, "pose covariance")
        self.assertGreaterEqual(results["filtered_count"], 2)
        first = results["results"][0]
        paths = {field["path"] for field in first["matched_fields"]}
        self.assertIn("pose.covariance", paths)
        self.assertIn(first["name"], ("/demo/amcl_pose", "/demo/odom"))

    def test_odometry_velocity_nested(self):
        results = search_catalog(self.catalog, "odometry velocity")
        self.assertEqual(results["results"][0]["name"], "/demo/odom")
        paths = {field["path"] for field in results["results"][0]["matched_fields"]}
        self.assertIn("twist.twist.linear.x", paths)
        self.assertNotIn("pose.pose.position.x", paths)

    def test_velocity_and_other_topics(self):
        results = search_catalog(self.catalog, "velocity")
        names = {r["name"] for r in results["results"]}
        self.assertIn("/demo/cmd_vel", names)
        self.assertIn("/demo/odom", names)
        self.assertNotIn("/demo/amcl_pose", names)

    def test_unknown_custom_type_not_claimed_resolved(self):
        record = next(r for r in self.catalog["topics"] if r["name"] == "/demo/missing")
        self.assertFalse(record["messages"][0]["resolved"])
        self.assertEqual(record["messages"][0]["fields"], [])

    def test_offline_fixture_service(self):
        with tempfile.TemporaryDirectory() as directory:
            fixture = Path(directory) / "fixture.json"
            fixture.write_text(json.dumps(self.catalog), encoding="utf-8")
            service = TopicService(fixture=str(fixture))
            info = service.scan()
            self.assertEqual(info["topic_count"], 5)
            self.assertEqual(info["source"], "fixture")
            result = service.search("pose covariance")
            self.assertEqual(result["source"], "fixture")
            self.assertGreater(result["filtered_count"], 0)


if __name__ == "__main__":
    unittest.main()
