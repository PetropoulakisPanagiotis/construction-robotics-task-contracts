"""Expand installed ROS 2 messages recursively; no topic subscriptions needed."""

import re
from functools import lru_cache
from typing import Dict, List, Optional


_TYPE_PATTERN = re.compile(r"\b([A-Za-z]\w*)/(?:msg/)?([A-Za-z]\w*)\b")
MAX_DEPTH = 10
MAX_FIELDS = 600


def nested_message_type(field_type: str) -> Optional[str]:
    """Accept ROS 2 field syntax such as pkg/Msg, pkg/msg/Msg, and arrays."""
    match = _TYPE_PATTERN.search(field_type)
    if match is None:
        return None
    return f"{match.group(1)}/msg/{match.group(2)}"


@lru_cache(maxsize=512)
def _load_fields(message_type: str) -> Dict[str, str]:
    from rosidl_runtime_py.utilities import get_message

    message_class = get_message(message_type)
    return dict(message_class.get_fields_and_field_types())


def inspect_message(message_type: str) -> dict:
    """Report actual field paths and types; clearly flag unresolved interfaces."""
    fields: List[dict] = []
    warnings: List[str] = []
    try:
        _load_fields(message_type)
    except (ImportError, LookupError, AttributeError, ValueError, RuntimeError) as exc:
        return {
            "type": message_type,
            "resolved": False,
            "fields": [],
            "warning": f"Message definition unavailable in this environment: {exc}",
        }

    def descend(current_type: str, prefix: str, stack: tuple, depth: int) -> None:
        if len(fields) >= MAX_FIELDS:
            if "Field-count limit reached" not in warnings:
                warnings.append("Field-count limit reached")
            return
        if depth > MAX_DEPTH:
            warnings.append(f"Depth limit reached under {prefix}")
            return
        if current_type in stack:
            warnings.append(f"Recursive message definition under {prefix}")
            return
        try:
            definitions = _load_fields(current_type)
        except (ImportError, LookupError, AttributeError, ValueError, RuntimeError) as exc:
            warnings.append(f"Nested interface {current_type} unavailable: {exc}")
            return
        for name, field_type in definitions.items():
            if len(fields) >= MAX_FIELDS:
                if "Field-count limit reached" not in warnings:
                    warnings.append("Field-count limit reached")
                return
            # ROS 2 sequence<...> and ...[N] fields are enumerated structurally,
            # not dereferenced into live array elements.
            array = field_type.startswith(("sequence<", "bounded_sequence<")) or bool(
                re.search(r"\[[^]]*\]$", field_type)
            )
            path = f"{prefix}.{name}" if prefix else name
            fields.append({"path": path, "type": field_type})
            child = nested_message_type(field_type)
            if child is not None:
                child_prefix = path + "[]" if array else path
                descend(child, child_prefix, stack + (current_type,), depth + 1)

    descend(message_type, "", (), 0)
    return {
        "type": message_type,
        "resolved": True,
        "fields": fields,
        "warning": "; ".join(dict.fromkeys(warnings)) if warnings else None,
    }


def build_catalog(topics: Dict[str, List[str]]) -> dict:
    """A scan snapshot; topic counts are unique graph names, not field count."""
    records = []
    for topic, types in topics.items():
        records.append({
            "name": topic,
            "messages": [inspect_message(msg_type) for msg_type in types],
        })
    return {"topic_count": len(records), "topics": records}
