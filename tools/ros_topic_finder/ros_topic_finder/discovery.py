"""Discover ROS graph topic/type pairs using the ROS 2 command-line interface."""

import re
import subprocess
from collections import defaultdict
from typing import Dict, List


_TOPIC_LINE = re.compile(r"^(/\S+)\s+\[([^]]+)\]\s*$")


class DiscoveryError(RuntimeError):
    """The ROS graph could not be inspected."""


def parse_topic_list(output: str) -> Dict[str, List[str]]:
    """Parse ``ros2 topic list -t``; aggregate repeated/multiple type rows."""
    topics = defaultdict(set)
    for raw_line in output.splitlines():
        match = _TOPIC_LINE.fullmatch(raw_line.strip())
        if match is None:
            continue
        topic, type_group = match.groups()
        for msg_type in type_group.split(","):
            msg_type = msg_type.strip()
            if re.fullmatch(r"[A-Za-z]\w*/msg/[A-Za-z]\w*", msg_type):
                topics[topic].add(msg_type)
    return {topic: sorted(types) for topic, types in sorted(topics.items())}


def discover_topics(timeout: float = 12.0, hidden: bool = False) -> Dict[str, List[str]]:
    """Call the ROS CLI without a shell; inherit the sourced ROS environment."""
    args = ["ros2", "topic", "list", "-t"]
    if hidden:
        args.append("--include-hidden-topics")
    try:
        result = subprocess.run(
            args, capture_output=True, text=True, check=False, timeout=timeout
        )
    except FileNotFoundError as exc:
        raise DiscoveryError("ros2 not found; source /opt/ros/humble/setup.bash") from exc
    except subprocess.TimeoutExpired as exc:
        raise DiscoveryError(f"ROS topic discovery timed out after {timeout:g}s") from exc
    if result.returncode != 0:
        message = result.stderr.strip() or result.stdout.strip()
        raise DiscoveryError(f"ros2 topic list failed: {message[:600]}")
    parsed = parse_topic_list(result.stdout)
    if result.stdout.strip() and not parsed:
        raise DiscoveryError("Unexpected output from ros2 topic list -t; cannot parse topic types")
    return parsed
