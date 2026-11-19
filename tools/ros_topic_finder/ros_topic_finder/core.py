"""ROS 2 CLI discovery, interface parsing, and reproducible topic ranking.

There is deliberately no publisher, subscription, or robot command path here.
"""

from __future__ import annotations

import json
import re
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Callable


TOPIC_RE = re.compile(r"^(?P<name>/\S+)\s+\[(?P<types>[^]]+)\]\s*$")
FIELD_RE = re.compile(
    r"^(?P<spaces>[ \t]*)(?P<type>[A-Za-z][\w/<>\[\],<=]*)\s+"
    r"(?P<field>[A-Za-z][A-Za-z0-9_]*)\s*(?:#.*)?$"
)
WORD_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)

# Retrieval vocabulary, not claims about actual robot topic existence.
ALIASES = {
    "pose": ("pose", "position", "orientation", "localization", "odometry", "odom", "transform"),
    "position": ("position", "pose", "translation", "location", "odometry"),
    "location": ("location", "position", "pose", "localization"),
    "orientation": ("orientation", "rotation", "quaternion", "yaw", "pose"),
    "velocity": ("velocity", "twist", "speed", "linear", "angular", "odom"),
    "speed": ("speed", "velocity", "twist", "odom"),
    "battery": ("battery", "charge", "voltage", "current", "percentage"),
    "laser": ("laser", "scan", "lidar", "range", "points"),
    "lidar": ("lidar", "scan", "laser", "pointcloud", "points"),
    "image": ("image", "camera", "compressed", "rgb", "depth"),
    "camera": ("camera", "image", "rgb", "depth", "optical"),
    "imu": ("imu", "angular", "linear", "acceleration", "orientation"),
    "joint": ("joint", "joints", "position", "effort"),
    "transform": ("transform", "tf", "translation", "rotation"),
    "map": ("map", "occupancy", "grid", "costmap"),
    "obstacle": ("obstacle", "scan", "laser", "pointcloud", "costmap"),
    "diagnostic": ("diagnostic", "status", "health", "fault"),
    "payload": ("payload", "load", "cargo", "material", "carrier"),
}
STOP_WORDS = {
    "find", "show", "me", "the", "a", "an", "of", "for", "which", "what",
    "where", "can", "i", "get", "is", "are", "that", "with", "to", "from",
    "information", "info", "topics", "topic", "message", "messages",
    "containing", "contain", "about", "robot", "give", "all", "data",
}
MAX_FIELDS = 400
MAX_DEF_CHARS = 60_000


class DiscoveryError(RuntimeError):
    """A CLI command could not be completed or parsed."""


@dataclass
class Field:
    path: str
    type: str


@dataclass
class Topic:
    name: str
    types: list[str]
    fields: dict[str, list[Field]] = field(default_factory=dict)
    definitions: dict[str, str] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)

    def to_dict(self, include_definitions: bool = False) -> dict:
        result = {
            "name": self.name,
            "types": self.types,
            "fields": {t: [asdict(f) for f in fs] for t, fs in self.fields.items()},
            "errors": self.errors,
        }
        if include_definitions:
            result["definitions"] = self.definitions
        return result


class RosCli:
    """Only a fixed set of read-only ROS commands is executed, never a shell."""

    def __init__(self, timeout: float = 8.0):
        if not 0.5 <= timeout <= 120:
            raise ValueError("timeout must be between 0.5 and 120 seconds")
        self.timeout = timeout

    def run(self, args: list[str]) -> str:
        if args[:3] not in (["ros2", "topic", "list"], ["ros2", "interface", "show"]):
            raise ValueError("Only ros2 topic list and interface show are allowed")
        try:
            result = subprocess.run(
                args, check=False, capture_output=True, text=True,
                timeout=self.timeout, errors="replace",
            )
        except FileNotFoundError as exc:
            raise DiscoveryError("'ros2' not found. Source /opt/ros/humble/setup.bash") from exc
        except subprocess.TimeoutExpired as exc:
            raise DiscoveryError(f"ROS command timed out after {self.timeout}s: {args[:3]}") from exc
        if result.returncode:
            raise DiscoveryError((result.stderr or result.stdout or "ROS command failed")[:600])
        if len(result.stdout) > 2_000_000:
            raise DiscoveryError("ROS output exceeds 2 MB safety limit")
        return result.stdout


def parse_topic_list(output: str) -> list[Topic]:
    topics: dict[str, Topic] = {}
    for line in output.splitlines():
        match = TOPIC_RE.fullmatch(line.strip())
        if not match:
            continue
        name = match.group("name")
        types = [t.strip() for t in match.group("types").split(",") if t.strip()]
        if not types:
            continue
        entry = topics.setdefault(name, Topic(name=name, types=[]))
        for item in types:
            if item not in entry.types:
                entry.types.append(item)
    return sorted(topics.values(), key=lambda t: t.name)


def parse_interface(output: str) -> list[Field]:
    """Parse indented, recursively expanded ``ros2 interface show`` output.

    Each field's path is a structural candidate, NOT a runtime observation.
    No guessed field is produced when a schema fails to resolve.
    """
    fields: list[Field] = []
    ancestors: list[tuple[int, str]] = []
    for line in output.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line.strip() in ("---",) or line.lstrip().startswith("==="):
            ancestors.clear()
            continue
        # ROS constant declarations have 'NAME=value' and are not fields.
        if re.search(r"\s[A-Za-z][A-Za-z0-9_]*=", line):
            continue
        match = FIELD_RE.fullmatch(line)
        if not match:
            continue
        indent = len(match.group("spaces").expandtabs(4))
        name = match.group("field")
        typ = match.group("type")
        while ancestors and ancestors[-1][0] >= indent:
            ancestors.pop()
        path = ".".join([ancestor[1] for ancestor in ancestors] + [name])
        fields.append(Field(path=path, type=typ))
        ancestors.append((indent, name))
        if len(fields) >= MAX_FIELDS:
            break
    return fields


@dataclass
class Snapshot:
    topics: list[Topic]
    created_at: str
    errors: list[str] = field(default_factory=list)

    def summary(self) -> dict:
        return {
            "total_topics": len(self.topics),
            "total_types": len({t for topic in self.topics for t in topic.types}),
            "unresolved_topics": sum(bool(t.errors) for t in self.topics),
            "created_at": self.created_at,
            "errors": self.errors,
        }

    def to_dict(self, include_definitions: bool = False) -> dict:
        return {
            **self.summary(),
            "topics": [t.to_dict(include_definitions) for t in self.topics],
        }


class Catalog:
    def __init__(self, cli: RosCli | None = None, max_workers: int = 4):
        self.cli = cli or RosCli()
        self.max_workers = max(1, min(8, max_workers))
        self._lock = threading.Lock()
        self._snapshot: Snapshot | None = None

    def scan(self, include_hidden: bool = False) -> Snapshot:
        # One ROS graph read, then one interface-show per UNIQUE type.
        cmd = ["ros2", "topic", "list", "-t"]
        if include_hidden:
            cmd.append("--include-hidden-topics")
        output = self.cli.run(cmd)
        topics = parse_topic_list(output)
        unique_types = sorted({t for topic in topics for t in topic.types})
        schemas: dict[str, tuple[str, list[Field], str | None]] = {}

        def fetch(msg_type: str) -> tuple[str, str, list[Field], str | None]:
            try:
                raw = self.cli.run(["ros2", "interface", "show", msg_type])
                parsed = parse_interface(raw)
                if not parsed:
                    return msg_type, raw[:MAX_DEF_CHARS], [], "No message fields could be parsed"
                return msg_type, raw[:MAX_DEF_CHARS], parsed, None
            except DiscoveryError as exc:
                return msg_type, "", [], str(exc)

        with ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            futures = [pool.submit(fetch, msg_type) for msg_type in unique_types]
            for future in as_completed(futures):
                msg_type, definition, parsed, error = future.result()
                schemas[msg_type] = definition, parsed, error
        for topic in topics:
            for msg_type in topic.types:
                raw, parsed, error = schemas[msg_type]
                topic.definitions[msg_type] = raw
                topic.fields[msg_type] = parsed
                if error:
                    topic.errors[msg_type] = error
        snapshot = Snapshot(topics=topics, created_at=datetime.now(timezone.utc).isoformat())
        with self._lock:
            self._snapshot = snapshot
        return snapshot

    def get(self) -> Snapshot | None:
        with self._lock:
            return self._snapshot


# Search operates on schema evidence only. No LLM-proposed names enter the catalog.
def tokens(text: str) -> set[str]:
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    return set(WORD_RE.findall(text.replace("_", " ").lower()))


def terms_for(query: str) -> set[str]:
    base = tokens(query) - STOP_WORDS
    expanded = set(base)
    for term in base:
        expanded.update(ALIASES.get(term, ()))
    return expanded


def descriptor(topic: Topic) -> str:
    pieces = [topic.name, *topic.types]
    for fields in topic.fields.values():
        pieces.extend(f"{f.path} {f.type}" for f in fields[:100])
    return " ".join(pieces)[:12_000]


def lexical_score(topic: Topic, query: str) -> tuple[float, list[str]]:
    base = tokens(query) - STOP_WORDS
    expanded = terms_for(query)
    if not base:
        return 0.0, []
    n = tokens(topic.name)
    types = set().union(*(tokens(t) for t in topic.types)) if topic.types else set()
    fields = set()
    for ff in topic.fields.values():
        for f in ff:
            fields.update(tokens(f.path))
            fields.update(tokens(f.type))
    # Primary exact matches outweigh less-specific synonyms.
    matched_exact = base & (n | types | fields)
    matched_related = (expanded - base) & (n | types | fields)
    coverage = len(matched_exact) / len(base)
    synonym_coverage = min(len(matched_related), 3) / 3
    signal = 0.0
    if base & n:
        signal = 0.95
    elif base & types:
        signal = 0.87
    elif base & fields:
        signal = 0.79
    elif expanded & n:
        signal = 0.72
    elif expanded & types:
        signal = 0.63
    elif expanded & fields:
        signal = 0.55
    if not signal:
        return 0.0, []
    score = min(1.0, 0.70 * signal + 0.24 * coverage + 0.06 * synonym_coverage)
    reasons = ["exact: " + ", ".join(sorted(matched_exact))] if matched_exact else []
    if matched_related:
        reasons.append("related: " + ", ".join(sorted(matched_related)[:5]))
    return round(score, 4), reasons


class ModelSearch:
    """Optional local retrieval model and local query expansion LLM.

    Models never define topics/types; they only influence ranking existing entries.
    """

    def __init__(self, engine: str = "keyword", device: str = "cpu", model_path: str | None = None):
        if engine not in {"keyword", "semantic", "llm"}:
            raise ValueError("engine must be keyword, semantic, or llm")
        if device not in {"cpu", "gpu", "auto"}:
            raise ValueError("device must be cpu, gpu, or auto")
        self.engine = engine
        self.device = device
        self.model_path = model_path
        self._encoder = None
        self._llm = None
        self._model_lock = threading.Lock()

    def _load_encoder(self):
        if self._encoder is None:
            try:
                import torch
                from sentence_transformers import SentenceTransformer
            except ImportError as exc:
                raise RuntimeError("Install optional semantic dependencies: pip install -r requirements-semantic.txt") from exc
            gpu = torch.cuda.is_available()
            if self.device == "gpu" and not gpu:
                raise RuntimeError("GPU selected, but PyTorch CUDA is unavailable. Try --device cpu")
            device = "cuda" if self.device == "gpu" or (self.device == "auto" and gpu) else "cpu"
            self._encoder = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2", device=device)
        return self._encoder

    def _expand_llm(self, query: str) -> str:
        if not self.model_path:
            raise RuntimeError("--model-path is required for llm mode")
        with self._model_lock:
            if self._llm is None:
                try:
                    from llama_cpp import Llama
                    from llama_cpp.llama_cpp import llama_supports_gpu_offload
                except ImportError as exc:
                    raise RuntimeError("Install llama-cpp-python for optional LLM mode") from exc
                gpu_available = bool(llama_supports_gpu_offload())
                if self.device == "gpu" and not gpu_available:
                    raise RuntimeError("llama.cpp was built without a GPU backend")
                use_gpu = self.device == "gpu" or (self.device == "auto" and gpu_available)
                self._llm = Llama(
                    model_path=self.model_path,
                    n_ctx=2048,
                    n_gpu_layers=-1 if use_gpu else 0,
                    verbose=False,
                )
            result = self._llm.create_chat_completion(
                messages=[
                    {"role": "system", "content": (
                        "Expand a natural-language query to search ROS 2 topics. "
                        "Return ONLY JSON with key 'terms' holding up to 6 short "
                        "English technical terms, no fabricated topic names and no commands."
                    )},
                    {"role": "user", "content": query},
                ],
                temperature=0.0,
                max_tokens=110,
            )
        content = result["choices"][0]["message"]["content"] or ""
        try:
            obj = json.loads(content)
            words = obj.get("terms", [])
            if not isinstance(words, list):
                return query
            additions = [w.strip() for w in words if isinstance(w, str)
                         and 1 <= len(w.strip()) <= 40 and re.fullmatch(r"[\w -]+", w.strip())]
            return query + " " + " ".join(additions[:6])
        except (json.JSONDecodeError, TypeError, AttributeError):
            return query

    def search(self, snapshot: Snapshot, query: str, limit: int = 30,
               min_score: float = 0.38) -> dict:
        query = query.strip()
        if not query or len(query) > 500:
            raise ValueError("Query must be between 1 and 500 characters")
        if not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        if not 0.0 <= min_score <= 1.0:
            raise ValueError("min_score must be between 0 and 1")
        expanded = self._expand_llm(query) if self.engine == "llm" else query
        base_scores = [lexical_score(t, expanded) for t in snapshot.topics]
        sem_scores = [0.0] * len(snapshot.topics)
        if self.engine in ("semantic", "llm") and snapshot.topics:
            import numpy as np
            with self._model_lock:
                encoder = self._load_encoder()
                vecs = encoder.encode(
                    [query] + [descriptor(t) for t in snapshot.topics],
                    normalize_embeddings=True, convert_to_numpy=True,
                    show_progress_bar=False,
                )
            sem_scores = np.maximum(0.0, vecs[1:] @ vecs[0]).tolist()
        matches = []
        for topic, (lex, reasons), sem in zip(snapshot.topics, base_scores, sem_scores):
            score = lex if self.engine == "keyword" else 0.65 * lex + 0.35 * float(sem)
            if score < min_score:
                continue
            matches.append({**topic.to_dict(), "score": round(score, 4),
                            "reasons": reasons, "semantic_similarity": round(float(sem), 4)})
        matches.sort(key=lambda x: (-x["score"], x["name"]))
        return {
            "query": query, "engine": self.engine, "device": self.device,
            **snapshot.summary(),
            "filtered_topics": len(matches),  # all above threshold, before display limit
            "shown_topics": min(len(matches), limit),
            "results": matches[:limit],
        }
