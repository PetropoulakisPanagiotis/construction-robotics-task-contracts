"""Deterministic, evidence-grounded ranking of real ROS message field paths."""

import re
from typing import Iterable, List


# Canonical intent -> words commonly used for the SAME concept in ROS interfaces.
CONCEPTS = {
    "pose": ("pose", "position", "orientation", "quaternion", "location", "localization"),
    "covariance": ("covariance", "uncertainty", "variance"),
    "velocity": ("velocity", "twist", "speed", "linear", "angular", "rate"),
    "odometry": ("odometry", "odom", "wheel odometry"),
    "acceleration": ("acceleration", "accel", "linear_acceleration"),
    "imu": ("imu", "inertial", "gyroscope", "accelerometer"),
    "tf": ("transform", "tf", "translation", "rotation"),
    "battery": ("battery", "voltage", "current", "charge", "power"),
    "laser": ("lidar", "laser", "scan", "ranges"),
    "pointcloud": ("pointcloud", "point_cloud", "cloud", "points"),
    "command": ("command", "cmd_vel", "setpoint", "target"),
    "status": ("status", "state", "health", "fault", "error"),
}


def tokens(text: str) -> set:
    """Split ROS snake_case names and natural-language strings consistently."""
    return set(re.findall(r"[a-z0-9]+", text.lower().replace("-", "_")))


def identify_intents(query: str, llm_intents: Iterable[str] = ()) -> List[str]:
    text = query.lower()
    query_tokens = tokens(query)
    selected = set()
    for concept, aliases in CONCEPTS.items():
        if concept in query_tokens:
            selected.add(concept)
        elif any(alias in query_tokens for alias in aliases if " " not in alias and "_" not in alias):
            selected.add(concept)
        elif any(alias in text for alias in aliases if " " in alias or "_" in alias):
            selected.add(concept)
    selected.update(intent for intent in llm_intents if intent in CONCEPTS)
    return sorted(selected)


def _has_intent(intent: str, field: str, msg_type: str, name: str) -> bool:
    """Field evidence for an intent; special-case odometry as topic/type context."""
    f = tokens(field)
    metadata = tokens(msg_type + " " + name)
    if intent == "odometry":
        return bool({"odom", "odometry"} & metadata)
    if intent == "command":
        return bool({"cmd", "command", "setpoint", "target"} & (metadata | f))
    target = set()
    for alias in CONCEPTS[intent]:
        target.update(tokens(alias))
    return bool(target & f) or (not f and bool(target & metadata))


def _field_score(query: str, intents: List[str], topic: str, msg_type: str, field: str) -> float:
    qtokens = tokens(query) - {"i", "am", "find", "topic", "topics", "the", "with",
                                 "has", "that", "for", "of", "in", "a", "information",
                                 "interested", "want", "show", "me", "robot", "data", "about"}
    path_tokens = tokens(field)
    name_tokens = tokens(topic)
    type_tokens = tokens(msg_type)
    direct = len(qtokens & path_tokens) * 2.5
    direct += len(qtokens & type_tokens) * 1.2
    direct += len(qtokens & name_tokens) * 1.2
    if not intents:
        return direct
    covered = sum(_has_intent(intent, field, msg_type, topic) for intent in intents)
    # Conjunctive filtering for multiple concepts: "odometry velocity" requires
    # both odometry context and a velocity-related field in the same message.
    if covered != len(intents):
        return 0.0
    # "pose covariance" should not be interpreted as any orientation covariance.
    # A top-level geometry_msgs/Pose type is also valid pose context.
    if "pose" in tokens(query) and "pose" not in (path_tokens | type_tokens):
        return 0.0
    # A query containing two concepts should prioritize a field satisfying both,
    # e.g. pose.covariance instead of pose.position.x.
    uncertainty_penalty = 1.5 if "covariance" in path_tokens and "covariance" not in qtokens else 0.0
    return round(direct + 2.0 * covered + 3.0 - uncertainty_penalty, 2)


def search_catalog(catalog: dict, query: str, llm_intents: Iterable[str] = (), limit: int = 40) -> dict:
    """Only return observed topic/type records; never synthesize missing ROS topics."""
    query = query.strip()
    if not query:
        return {
            "topic_count": catalog["topic_count"], "filtered_count": catalog["topic_count"],
            "query": query, "intents": [], "results": [
                {**topic, "score": 0.0, "matched_fields": []}
                for topic in catalog["topics"][:limit]
            ],
        }
    intents = identify_intents(query, llm_intents)
    results = []
    for topic in catalog["topics"]:
        matched = []
        best = 0.0
        for message in topic["messages"]:
            msg_type = message["type"]
            for field in message["fields"]:
                score = _field_score(query, intents, topic["name"], msg_type, field["path"])
                if score > 0:
                    matched.append({"path": field["path"], "type": field["type"],
                                    "message_type": msg_type, "score": score})
                    best = max(best, score)
            # A matching topic or message type is valid evidence even when a custom
            # interface has not been sourced. Its individual fields remain UNKNOWN.
            name_type = topic["name"] + " " + msg_type
            text_tokens = tokens(name_type)
            overlaps = len(tokens(query) & text_tokens)
            context = sum(_has_intent(i, "", msg_type, topic["name"]) for i in intents)
            # For combined concepts, do not pad results using a single matching
            # word in the topic name; require all requested concepts.
            if len(intents) <= 1 or context == len(intents):
                best = max(best, overlaps * 1.3 + context * 1.5)
        if best > 0:
            matched.sort(key=lambda row: (-row["score"], row["path"]))
            results.append({**topic, "score": round(best, 2), "matched_fields": matched[:12]})
    results.sort(key=lambda row: (-row["score"], row["name"]))
    return {
        "topic_count": catalog["topic_count"],
        "filtered_count": len(results),  # before UI pagination/limit
        "query": query,
        "intents": intents,
        "results": results[:limit],
    }
