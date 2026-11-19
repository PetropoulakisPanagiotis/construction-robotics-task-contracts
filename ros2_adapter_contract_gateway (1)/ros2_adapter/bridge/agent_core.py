"""Kafka side of every agent adapter, without ROS.

Shared by the ROS 2 bridge (kafka_ros2_bridge.py), the robot-specific wrappers
in ros2_adapter/ and the simulated agents, so all of them follow exactly the
same contract (messages: envelope.py, schemas/*.v2.schema.json):

  agent.task, header.agentId == ROBOT_ID (own consumer group per agent):
    extension.eval.benchmark           -> received + completed, never executed
                                          (scenarios A and C)
    messageId already handled          -> received with duplicate=true, not executed
                                          again (replay after a reconnect, C3)
    in a safety stop                   -> failed, errorCode SAFETY_STOP
    expiresAt in the past              -> failed, errorCode EXPIRED, not executed
    invalid task                       -> failed, errorCode INVALID_TASK
    taskType this agent can't do       -> failed, errorCode UNSUPPORTED_TASK_TYPE
    otherwise                          -> received, then execute(task, meta); the
                                          controller's running/completed/failed come
                                          back through controller_feedback()

  agent.command, header.agentId == ROBOT_ID:
    ping                               -> agent.state (causationId = the ping), e.g. the
                                          registry's availability check, the runner preflight
    pause / resume / stop / cancel     -> control(payload, header) of the controller, then
                                          agent.state with the new availability. Without a
                                          control callback they are logged and ignored.

  agent.safety, header.agentId == ROBOT_ID (not the adapter's own messages):
    emergencyStop / protectiveStop     -> availability safetyStop until release; new tasks
                                          are refused; on_safety(payload, header) stops the
                                          controller
    release                            -> availability back to available / busy
    zoneViolation                      -> on_safety(...) only

Every feedback carries causationId = the task's messageId and echoes the task's
extension.eval block (plus tsConsumeNs, partition, offset, clock offset,
tsFeedbackPublishNs); every message carries the eval-* Kafka headers read by
evaluation-service/collector.py.

Offset commit (COMMIT_MODE):
  received (default)  the task's offset is stored and committed only after its
                      `received` (or failed) feedback was confirmed by the broker.
                      Tasks are delivered at least once up to acceptance; a
                      replay after a crash or reconnect is filtered by messageId. The
                      handled ids are kept in STATE_DIR, so a restart doesn't re-execute.
  auto                librdkafka auto-commit of everything polled (the old behaviour).

At-least-once execution (inbox, STATE_DIR/inbox_<ROBOT_ID>/):
  An accepted task is written to the inbox (one JSON file, fsync'ed) before its offset
  is committed, and removed only when the broker has confirmed its completed / failed
  feedback. A restarted adapter executes the pending tasks again before it reads Kafka:
  expired ones fail with EXPIRED, older ones than RESUME_MAX_AGE_S with STALE, and of
  the rest only the newest runs (a running feedback "re-executed after adapter
  restart"); the others fail with PREEMPTED, as a new task preempts a running one.
  In a safety stop (persisted in STATE_DIR too) all of them fail with SAFETY_STOP.
  Kafka's replay of the same task is a duplicate (received, duplicate=true), so a
  task runs once per adapter life: twice only if the adapter dies after the controller
  finished it but before the broker confirmed the final feedback.

  Crash windows (handle_task):
    poll -> produce(received) -> inbox + messageId persisted -> broker confirms -> commit
         -> execute -> ... -> final feedback confirmed -> removed from the inbox
  CRASH_AT (comma list, fault injection for experiments/crash_windows.py only) ends the
  process with exit code 137 at after_received, after_persist, after_commit or
  after_final (final feedback handed to the producer, not yet confirmed).

Configuration (environment, read by CoreConfig.from_env):
  KAFKA_GROUP_ID            consumer group, default ros2_bridge_<ROBOT_ID>
  KAFKA_OFFSET_RESET        latest (default) | earliest, only for a group without offsets
  KAFKA_TOPIC_TASK          default agent.task
  KAFKA_TOPIC_FEEDBACK      default agent.feedback
  KAFKA_TOPIC_STATE         default agent.state
  KAFKA_TOPIC_COMMAND       default agent.command
  KAFKA_TOPIC_SAFETY        default agent.safety
  AGENT_TYPE                header.agentType of every message, e.g. mobile_robot (optional)
  EXTENSION_SCHEMA_REF      schemaRef put on extension fields the controller reports,
                            e.g. ext.mobile_robot.husky_a200.v1 (optional)
  ROS_ROBOT_IDS             comma list of robot ids the controller writes into its
                            feedback, default ROBOT_ID
  ACK_ON_RECEIVE            1 (default) publish `received` for every task
  DEFAULT_PROJECT_ID        projectId used in feedback when the task has none
  COMMIT_MODE               received (default) | auto
  STATE_DIR                 where handled messageIds are kept, default ~/.ibrc_bridge;
                            off = memory only
  DEDUP_SIZE                number of remembered messageIds, default 10000
  RESUME_DELAY_S            wait before re-executing inbox tasks after a start, default 2
                            (lets the controller come up, e.g. the first pose)
  RESUME_MAX_AGE_S          inbox tasks accepted longer ago fail with STALE, default 3600

  Kafka client settings, all set explicitly (no hidden librdkafka defaults; listed by
  status() and logged on start):
  KAFKA_MESSAGE_TIMEOUT_MS  how long the producer keeps an unconfirmed message (feedback,
                            state) while the broker is unreachable; 0 = forever (default),
                            so no feedback is dropped during an outage of any length
  KAFKA_SESSION_TIMEOUT_MS  default 45000: the broker removes a silent consumer from its
                            group after this time; it rejoins on reconnect
  KAFKA_HEARTBEAT_MS        default 3000
  KAFKA_RECONNECT_BACKOFF_MS / KAFKA_RECONNECT_BACKOFF_MAX_MS
                            default 100 / 1000: retry interval after a lost connection
                            (librdkafka's default maximum is 10000)
  Fixed: producer acks=all, enable.idempotence=true, retries=2147483647,
  max.in.flight.requests.per.connection=5 (order kept under retries), linger.ms=0;
  consumer enable.auto.commit=true with enable.auto.offset.store=false (only offsets
  stored by the core after `received` are committed).
  EVAL_CLOCK_URL           reference clock (GET -> {"timeNs": ...}) of the evaluation
                            service; off disables. Measured every CLOCK_SYNC_S (60) s,
                            samples less precise than CLOCK_MAX_UNCERTAINTY_MS (25) are
                            rejected.
"""
import collections
import hashlib
import http.client
import json
import os
import threading
import time
import urllib.parse
from dataclasses import dataclass

from confluent_kafka import Consumer, Producer

import envelope as env
import protocol

CORE_VERSION = "3.1.0"

H_TS = "eval-ts-ns"
H_OFFSET = "eval-clock-offset-ns"
H_UNCERTAINTY = "eval-clock-uncertainty-ns"
H_CONSUME = "eval-consume-ns"

COMMIT_MODES = ("received", "auto")
STOP_EVENTS = ("emergencyStop", "protectiveStop")
CRASH_POINTS = ("after_received", "after_persist", "after_commit", "after_final")


def _split(value: str) -> list:
    return [s.strip() for s in (value or "").split(",") if s.strip()]


# --------------------------------------------------------------------------- clock
class ClockSync:
    """Offset of the local clock to the evaluation service: request/response offset
    estimation over HTTP (Cristian's algorithm), not NTP.

    offset_ns = server_time - local_time, from the sample with the shortest
    round trip; uncertainty_ns = half that round trip.
    """

    def __init__(self, url, samples=8, interval_s=60.0, max_uncertainty_ms=25.0):
        self.url = url
        self.samples = samples
        self.interval_s = interval_s
        self.max_uncertainty_ms = max_uncertainty_ms
        self.offset_ns = None
        self.uncertainty_ns = None

    @classmethod
    def from_env(cls, host_address="", env=os.environ):
        url = (env.get("EVAL_CLOCK_URL") or "").strip() or (
            f"http://{host_address}:8080/eval/clock" if host_address else "")
        if not url or url.lower() == "off":
            return None
        return cls(url, interval_s=float(env.get("CLOCK_SYNC_S", "60")),
                   max_uncertainty_ms=float(env.get("CLOCK_MAX_UNCERTAINTY_MS", "25")))

    def measure(self):
        # One kept-alive connection, opened by a warm-up request, so connection
        # setup and name resolution don't skew the sampled round trips.
        url = urllib.parse.urlsplit(self.url)
        conn_cls = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection
        conn = conn_cls(url.hostname, url.port, timeout=2)

        def server_ns():
            conn.request("GET", url.path)
            return int(json.loads(conn.getresponse().read())["timeNs"])

        try:
            server_ns()
            best = None
            for _ in range(self.samples):
                t0 = time.time_ns()
                server = server_ns()
                t1 = time.time_ns()
                if best is None or t1 - t0 < best[0]:
                    best = (t1 - t0, server - (t0 + t1) // 2)
        finally:
            conn.close()
        uncertainty_ns, offset_ns = best[0] // 2, best[1]
        if uncertainty_ns > self.max_uncertainty_ms * 1e6:
            raise RuntimeError(
                f"offset {offset_ns / 1e6:+.2f} ms rejected, uncertainty ±{uncertainty_ns / 1e6:.2f} ms "
                f"> {self.max_uncertainty_ms:g} ms; keeping the previous offset"
            )
        self.uncertainty_ns, self.offset_ns = uncertainty_ns, offset_ns

    def run_forever(self, log):
        while True:
            try:
                self.measure()
                log(f"Clock offset to evaluation service: {self.offset_ns / 1e6:+.2f} ms "
                    f"(±{self.uncertainty_ns / 1e6:.2f} ms)")
            except Exception as e:
                log(f"Clock sync failed: {e}")
            time.sleep(self.interval_s)

    def start(self, log):
        threading.Thread(target=self.run_forever, args=(log,), daemon=True, name="clock-sync").start()
        return self


# --------------------------------------------------------------------------- dedup
class SeenMessages:
    """messageIds of handled tasks (bounded, oldest dropped first).

    With a path the ids are appended to a text file and reloaded on start, so a
    restarted adapter doesn't execute tasks Kafka replays to it again.
    """

    def __init__(self, size=10000, path=""):
        self.size = size
        self.path = path
        self.ids = collections.OrderedDict()
        self.lock = threading.Lock()
        self.lines = 0
        if path:
            self._load()

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                lines = [line.strip() for line in f if line.strip()]
        except FileNotFoundError:
            return
        for mid in lines[-self.size:]:
            self.ids[mid] = None
        self.lines = len(lines)

    def __contains__(self, message_id):
        with self.lock:
            return message_id in self.ids

    def __len__(self):
        return len(self.ids)

    def add(self, message_id):
        if not message_id:
            return
        with self.lock:
            if message_id in self.ids:
                return
            self.ids[message_id] = None
            while len(self.ids) > self.size:
                self.ids.popitem(last=False)
            if self.path:
                self._persist(message_id)

    def _persist(self, message_id):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        if self.lines >= 2 * self.size:
            # Compact: keep only the remembered ids.
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.writelines(f"{mid}\n" for mid in self.ids)
            os.replace(tmp, self.path)
            self.lines = len(self.ids)
            return
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(f"{message_id}\n")
        self.lines += 1


def _write_atomic(path, data: dict):
    """Write JSON so that a crash leaves either the old or the new file, never half of one."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class Inbox:
    """Accepted tasks whose final feedback the broker has not confirmed yet.

    With a directory every task is one JSON file {messageId, task, acceptedNs,
    consumeNs, partition, offset}, so a restarted adapter can execute it again
    (at-least-once execution). Without a directory it is kept in memory only.
    """

    def __init__(self, path=""):
        self.path = path
        self.lock = threading.Lock()
        self.entries = {}  # messageId -> entry
        if path:
            self._load()

    def _file(self, message_id):
        return os.path.join(self.path, hashlib.sha1(message_id.encode("utf-8")).hexdigest() + ".json")

    def _load(self):
        if not os.path.isdir(self.path):
            return
        for name in os.listdir(self.path):
            if not name.endswith(".json"):
                continue
            try:
                with open(os.path.join(self.path, name), encoding="utf-8") as f:
                    entry = json.load(f)
                self.entries[entry["messageId"]] = entry
            except Exception:  # a file cut off by a crash can only be a .tmp, but be safe
                continue

    def add(self, message_id, task, meta):
        entry = {"messageId": message_id, "task": task, "acceptedNs": time.time_ns(),
                 "consumeNs": meta.get("consumeNs"), "partition": meta.get("partition"),
                 "offset": meta.get("offset")}
        with self.lock:
            self.entries[message_id] = entry
            if self.path:
                _write_atomic(self._file(message_id), entry)

    def remove(self, message_id):
        if not message_id:
            return
        with self.lock:
            if self.entries.pop(message_id, None) is None:
                return
            if self.path:
                try:
                    os.remove(self._file(message_id))
                except FileNotFoundError:
                    pass

    def pending(self) -> list:
        """Entries, oldest accepted first."""
        with self.lock:
            return sorted(self.entries.values(), key=lambda e: e.get("acceptedNs") or 0)

    def __contains__(self, message_id):
        with self.lock:
            return message_id in self.entries

    def __len__(self):
        return len(self.entries)


class PersistedValue:
    """One small JSON value in a file (e.g. the safety stop), memory only without a path."""

    def __init__(self, path=""):
        self.path = path
        self.value = None
        if path:
            try:
                with open(path, encoding="utf-8") as f:
                    self.value = json.load(f).get("value")
            except (FileNotFoundError, ValueError):
                self.value = None

    def set(self, value):
        if value == self.value:
            return
        self.value = value
        if self.path:
            _write_atomic(self.path, {"value": value})


# --------------------------------------------------------------------------- config
@dataclass
class CoreConfig:
    robot_id: str
    broker: str
    source: str
    label: str = "robot"
    group_id: str = ""
    offset_reset: str = "latest"
    topic_task: str = env.TOPICS["task"]
    topic_feedback: str = env.TOPICS["feedback"]
    topic_state: str = env.TOPICS["state"]
    topic_command: str = env.TOPICS["command"]
    topic_safety: str = env.TOPICS["safety"]
    supported_task_types: tuple = protocol.SUPPORTED_TASK_TYPES
    agent_type: str = None
    extension_schema_ref: str = None
    controller_ids: frozenset = frozenset()
    ack_on_receive: bool = True
    default_project_id: str = None
    commit_mode: str = "received"
    state_dir: str = ""
    dedup_size: int = 10000
    in_flight_ttl_s: float = 3600.0
    resume_delay_s: float = 2.0
    resume_max_age_s: float = 3600.0
    message_timeout_ms: int = 0
    session_timeout_ms: int = 45000
    heartbeat_ms: int = 3000
    reconnect_backoff_ms: int = 100
    reconnect_backoff_max_ms: int = 1000
    crash_at: frozenset = frozenset()

    def __post_init__(self):
        if not self.robot_id:
            raise ValueError("robot_id is required")
        if not self.broker:
            raise ValueError("broker is required")
        if self.commit_mode not in COMMIT_MODES:
            raise ValueError(f"COMMIT_MODE must be one of {', '.join(COMMIT_MODES)}")
        unknown = set(self.supported_task_types) - set(env.TASK_TYPES)
        if unknown:
            raise ValueError(f"unknown task type(s) {', '.join(sorted(unknown))}; "
                             f"known: {', '.join(env.TASK_TYPES)}")
        self.group_id = self.group_id or f"ros2_bridge_{self.robot_id}"
        self.controller_ids = frozenset(self.controller_ids or {self.robot_id})
        self.supported_task_types = tuple(self.supported_task_types)
        unknown = set(self.crash_at) - set(CRASH_POINTS)
        if unknown:
            raise ValueError(f"unknown CRASH_AT point(s) {', '.join(sorted(unknown))}; "
                             f"known: {', '.join(CRASH_POINTS)}")

    @property
    def dedup_path(self):
        return os.path.join(self.state_dir, f"seen_{self.robot_id}.txt") if self.state_dir else ""

    @property
    def inbox_path(self):
        return os.path.join(self.state_dir, f"inbox_{self.robot_id}") if self.state_dir else ""

    @property
    def safety_path(self):
        return os.path.join(self.state_dir, f"safety_{self.robot_id}.json") if self.state_dir else ""

    def producer_config(self) -> dict:
        return {
            "bootstrap.servers": self.broker,
            "client.id": f"agent-{self.robot_id}",
            "acks": "all",
            "enable.idempotence": True,
            "retries": 2147483647,
            "max.in.flight.requests.per.connection": 5,
            "linger.ms": 0,
            "message.timeout.ms": self.message_timeout_ms,
            "reconnect.backoff.ms": self.reconnect_backoff_ms,
            "reconnect.backoff.max.ms": self.reconnect_backoff_max_ms,
            # librdkafka leaves Nagle on; with delayed ACKs that adds ~40 ms to
            # small messages (measured in the P5 end-to-end run).
            "socket.nagle.disable": True,
        }

    def consumer_config(self) -> dict:
        return {
            "bootstrap.servers": self.broker,
            "group.id": self.group_id,
            "auto.offset.reset": self.offset_reset,
            "enable.auto.commit": True,
            "auto.commit.interval.ms": 1000,
            # received: offsets are stored by hand once a task is handled.
            "enable.auto.offset.store": self.commit_mode == "auto",
            "session.timeout.ms": self.session_timeout_ms,
            "heartbeat.interval.ms": self.heartbeat_ms,
            "reconnect.backoff.ms": self.reconnect_backoff_ms,
            "reconnect.backoff.max.ms": self.reconnect_backoff_max_ms,
            "socket.nagle.disable": True,
        }

    @classmethod
    def from_env(cls, robot_id, broker, source, label="robot",
                 supported_task_types=protocol.SUPPORTED_TASK_TYPES, env=os.environ):
        def get(name, default=""):
            return (env.get(name) or default).strip()

        state_dir = get("STATE_DIR", os.path.join(os.path.expanduser("~"), ".ibrc_bridge"))
        return cls(
            robot_id=robot_id,
            broker=broker,
            source=source,
            label=label,
            group_id=get("KAFKA_GROUP_ID"),
            offset_reset=get("KAFKA_OFFSET_RESET", "latest"),
            topic_task=get("KAFKA_TOPIC_TASK", cls.topic_task),
            topic_feedback=get("KAFKA_TOPIC_FEEDBACK", cls.topic_feedback),
            topic_state=get("KAFKA_TOPIC_STATE", cls.topic_state),
            topic_command=get("KAFKA_TOPIC_COMMAND", cls.topic_command),
            topic_safety=get("KAFKA_TOPIC_SAFETY", cls.topic_safety),
            supported_task_types=tuple(supported_task_types),
            agent_type=get("AGENT_TYPE") or None,
            extension_schema_ref=get("EXTENSION_SCHEMA_REF") or None,
            controller_ids=frozenset(_split(get("ROS_ROBOT_IDS", robot_id))),
            ack_on_receive=get("ACK_ON_RECEIVE", "1") == "1",
            default_project_id=get("DEFAULT_PROJECT_ID") or None,
            commit_mode=get("COMMIT_MODE", "received").lower(),
            state_dir="" if state_dir.lower() == "off" else state_dir,
            dedup_size=int(get("DEDUP_SIZE", "10000")),
            resume_delay_s=float(get("RESUME_DELAY_S", "2")),
            resume_max_age_s=float(get("RESUME_MAX_AGE_S", "3600")),
            message_timeout_ms=int(get("KAFKA_MESSAGE_TIMEOUT_MS", "0")),
            session_timeout_ms=int(get("KAFKA_SESSION_TIMEOUT_MS", "45000")),
            heartbeat_ms=int(get("KAFKA_HEARTBEAT_MS", "3000")),
            reconnect_backoff_ms=int(get("KAFKA_RECONNECT_BACKOFF_MS", "100")),
            reconnect_backoff_max_ms=int(get("KAFKA_RECONNECT_BACKOFF_MAX_MS", "1000")),
            crash_at=frozenset(_split(get("CRASH_AT"))),
        )


# --------------------------------------------------------------------------- core
class AgentCore:
    """Kafka consumer/producer of one agent plus the evaluation contract.

    execute(task, meta) is called (on the consumer thread) for every accepted
    task; it must hand the task to the controller and return quickly. Raising
    an exception reports the task as failed (EXEC_ERROR).
    control(payload, header) gets pause / resume / stop / cancel from agent.command;
    on_safety(payload, header) gets the agent.safety events. Both are optional.
    """

    def __init__(self, cfg: CoreConfig, execute=None, log=print, clock=None,
                 producer=None, consumer=None, control=None, on_safety=None,
                 preflight_task=None):
        self.cfg = cfg
        self.execute = execute
        self.control = control
        self.on_safety = on_safety
        self.preflight_task = preflight_task  # optional, checked before ACK and before restart replay
        self.log = log
        self.clock = clock
        self.producer = producer or Producer(cfg.producer_config())
        self.consumer = consumer or Consumer(cfg.consumer_config())
        self.handlers = {}  # extra topic -> fn(raw bytes)
        self.in_flight = {}  # taskId -> meta of the task handed to the controller
        self.lock = threading.Lock()
        self.running = False
        self.thread = None
        self.counts = collections.Counter()
        self.paused = False
        self.reload_state()

    def reload_state(self):
        """(Re)load what survives a restart from STATE_DIR: handled messageIds, the inbox
        and the safety stop. The inbox is executed again at the next start()."""
        self.seen = SeenMessages(self.cfg.dedup_size, self.cfg.dedup_path)
        self.inbox = Inbox(self.cfg.inbox_path)
        self._safety = PersistedValue(self.cfg.safety_path)
        self.resume_due = True

    @property
    def safety_stop(self):
        """The stop event while in a safety stop (persisted, so a restart stays stopped), else None."""
        return self._safety.value

    @safety_stop.setter
    def safety_stop(self, event):
        self._safety.set(event)

    def _crash_point(self, name):
        """Fault injection for experiments/crash_windows.py: die like a killed process."""
        if name in self.cfg.crash_at:
            self.log(f"CRASH_AT {name}: exiting with code 137")
            os._exit(137)

    # ------------------------------------------------------------ lifecycle
    def add_handler(self, topic, fn):
        """Also consume `topic`; fn(raw bytes) is called for every message."""
        self.handlers[topic] = fn

    @property
    def topics(self):
        return [self.cfg.topic_task, self.cfg.topic_command, self.cfg.topic_safety, *self.handlers]

    def start(self):
        self.running = True
        self.consumer.subscribe(self.topics)
        self.thread = threading.Thread(target=self.consume_loop, daemon=True,
                                       name=f"kafka-{self.cfg.robot_id}")
        self.thread.start()
        self.log(f"Agent core {CORE_VERSION} for '{self.cfg.robot_id}': group {self.cfg.group_id}, "
                 f"commit {self.cfg.commit_mode}, dedup {self.cfg.dedup_path or 'memory'} "
                 f"({len(self.seen)} known), inbox {len(self.inbox)} pending, "
                 f"task types {', '.join(self.cfg.supported_task_types) or 'none'}")
        self.log(f"Kafka settings: {json.dumps(self.kafka_settings(), sort_keys=True)}")
        return self

    def kafka_settings(self) -> dict:
        """The client settings in effect (without the broker address), for logs and status."""
        drop = ("bootstrap.servers", "client.id", "group.id")
        return {
            "producer": {k: v for k, v in self.cfg.producer_config().items() if k not in drop},
            "consumer": {k: v for k, v in self.cfg.consumer_config().items() if k not in drop},
            "groupId": self.cfg.group_id,
        }

    def stop(self, flush_s=5):
        self.running = False
        if self.thread is not None:
            self.thread.join(timeout=2)
        try:
            self.producer.flush(flush_s)
        finally:
            self.consumer.close()

    def status(self) -> dict:
        with self.lock:
            in_flight = len(self.in_flight)
        return {
            "agentId": self.cfg.robot_id,
            "coreVersion": CORE_VERSION,
            "groupId": self.cfg.group_id,
            "commitMode": self.cfg.commit_mode,
            "availability": self.availability(),
            "inFlight": in_flight,
            "inbox": len(self.inbox),
            "counts": dict(self.counts),
            "kafka": self.kafka_settings(),
            "clockOffsetNs": self.clock.offset_ns if self.clock else None,
            "clockUncertaintyNs": self.clock.uncertainty_ns if self.clock else None,
        }

    def availability(self) -> str:
        if self.safety_stop:
            return "safetyStop"
        if self.paused:
            return "paused"
        with self.lock:
            return "busy" if self.in_flight else "available"

    def active_task_id(self):
        with self.lock:
            if not self.in_flight:
                return None
            return max(self.in_flight.values(), key=lambda m: m["dispatchedMonoNs"] or 0)["taskId"]

    # ------------------------------------------------------------ Kafka out
    def eval_headers(self, consume_ns=None):
        """Kafka headers for the evaluation collector: send time on this clock plus
        the measured offset to the evaluation service (absent until measured)."""
        headers = [(H_TS, str(time.time_ns()))]
        if self.clock and self.clock.offset_ns is not None:
            headers.append((H_OFFSET, str(self.clock.offset_ns)))
            headers.append((H_UNCERTAINTY, str(self.clock.uncertainty_ns)))
        if consume_ns is not None:
            headers.append((H_CONSUME, str(consume_ns)))
        return headers

    def produce(self, topic, key, message, consume_ns=None, on_delivered=None):
        """Hand a message to the producer. on_delivered() runs once the broker confirmed it."""
        self.producer.produce(topic, key=key.encode("utf-8"), value=json.dumps(message).encode("utf-8"),
                              headers=self.eval_headers(consume_ns), callback=self.delivery_callback(on_delivered))
        self.producer.poll(0)

    def delivery_callback(self, on_delivered=None):
        if on_delivered is None:
            return self.delivery_report

        def report(err, msg):
            self.delivery_report(err, msg)
            if err is None:
                on_delivered()
        return report

    def delivery_report(self, err, msg):
        if err is not None:
            self.counts["deliveryErrors"] += 1
            self.log(f"Kafka delivery failed: {err}")

    def extension(self, fields=None, eval_block=None):
        """extension for an outgoing message: the controller's own fields under
        cfg.extension_schema_ref, plus the eval block. None if empty."""
        ext = dict(fields or {})
        if ext and not ext.get("schemaRef"):
            if self.cfg.extension_schema_ref:
                ext["schemaRef"] = self.cfg.extension_schema_ref
            else:
                self.log(f"Dropping extension fields {sorted(ext)}: set EXTENSION_SCHEMA_REF")
                ext = {}
        if eval_block:
            ext["eval"] = eval_block
        return ext or None

    def publish_state(self, pose=None, joint_state=None, battery_pct=None, extension=None, **header_kw):
        """agent.state with whatever the adapter has, plus availability and the active task.
        joint_state = (names, positions[, velocities])."""
        message = env.state_message(
            self.cfg.robot_id, self.cfg.source, pose=pose, joint_state=joint_state, battery_pct=battery_pct,
            availability=self.availability(), active_task_id=self.active_task_id(),
            extension=self.extension(extension), agent_type=self.cfg.agent_type, **header_kw)
        self.produce(self.cfg.topic_state, self.cfg.robot_id, message)
        return message

    def publish_safety(self, event, reason=None, zone=None, pose=None):
        """An event the agent detected itself (e.g. a person in its zone) -> agent.safety."""
        message = env.safety_message(self.cfg.robot_id, self.cfg.source, event, reason=reason, zone=zone,
                                     pose=pose, agent_type=self.cfg.agent_type)
        self.produce(self.cfg.topic_safety, self.cfg.robot_id, message)
        return message

    def server_now_ns(self):
        """Now on the evaluation service's (backbone's) clock, if the offset is known."""
        offset = self.clock.offset_ns if self.clock and self.clock.offset_ns is not None else 0
        return time.time_ns() + offset

    # ------------------------------------------------------------ Kafka in
    def consume_loop(self):
        if self.resume_due:
            # Before Kafka: the inbox tasks are older than anything Kafka still holds for us.
            deadline = time.monotonic() + self.cfg.resume_delay_s
            while self.running and time.monotonic() < deadline:
                time.sleep(0.05)
            try:
                self.resume_pending()
            except Exception as e:
                self.log(f"Re-executing the inbox failed: {e}")
        while self.running:
            msg = self.consumer.poll(0.2)
            consume_ns = time.time_ns()
            if msg is None:
                continue
            if msg.error():
                self.log(f"Kafka error: {msg.error()}")
                continue
            try:
                self.handle_message(msg, consume_ns)
            except Exception as e:
                self.log(f"Failed to handle {msg.topic()} message: {e}")
                self._store(msg)

    def handle_message(self, msg, consume_ns=None):
        raw = msg.value() or b""
        topic = msg.topic()
        if topic == self.cfg.topic_task:
            self.handle_task(raw, consume_ns, msg)
            return
        try:
            if topic == self.cfg.topic_command:
                self.handle_command(raw)
            elif topic == self.cfg.topic_safety:
                self.handle_safety(raw)
            elif topic in self.handlers:
                self.handlers[topic](raw)
        finally:
            self._store(msg)

    def _own(self, raw: bytes, what: str):
        """Decoded message if it is addressed to this agent, else None."""
        try:
            message = json.loads(raw.decode("utf-8"))
        except Exception:
            self.log(f"Skipping non-JSON {what}")
            return None
        if env.split(message)[0].get("agentId") != self.cfg.robot_id:
            return None  # another agent's message
        return message

    def handle_task(self, raw: bytes, consume_ns=None, msg=None):
        """One agent.task message. `msg` (the Kafka message) is used for the
        partition/offset in the eval block and for the offset commit."""
        consume_ns = consume_ns if consume_ns is not None else time.time_ns()
        task = self._own(raw, "task")
        if task is None:
            self._store(msg)
            return

        self.counts["tasks"] += 1
        meta = self.task_meta(task, consume_ns, msg.partition() if msg is not None else None,
                              msg.offset() if msg is not None else None)
        message_id = meta["messageId"]
        self.log(f"[TASK] {meta['taskId']} {meta['taskType']} ({message_id})")

        if message_id and message_id in self.seen:
            self.counts["duplicates"] += 1
            self.log(f"Duplicate delivery of {message_id}, not executed again")
            if meta["taskId"]:
                self.send_feedback(meta, "received", duplicate=True,
                                   message="duplicate delivery, not executed again")
            self._commit_after_delivery(msg)
            return

        if protocol.is_benchmark(task) and meta["taskId"]:
            self.counts["benchmark"] += 1
            self.send_feedback(meta, "received")
            self.send_feedback(meta, "completed", execution_ms=0.0)
            self._accept(message_id, msg)
            return

        if self.safety_stop:
            self.counts["refused"] += 1
            self.reject(meta, "SAFETY_STOP", f"{self.cfg.label} is in a safety stop ({self.safety_stop})", msg)
            return

        expires_ns = protocol.expires_at_ns(task)
        if expires_ns is not None and self.server_now_ns() > expires_ns:
            self.counts["expired"] += 1
            late_s = (self.server_now_ns() - expires_ns) / 1e9
            self.reject(meta, "EXPIRED", f"task expired {late_s:.1f} s ago, not executed", msg)
            return

        error = protocol.validate_task(task, robot_label=f"the {self.cfg.label}", supported=env.TASK_TYPES)
        if error:
            self.counts["invalid"] += 1
            self.reject(meta, "INVALID_TASK", f"Invalid task: {error}", msg)
            return
        if meta["taskType"] not in self.cfg.supported_task_types:
            self.counts["unsupported"] += 1
            self.reject(meta, "UNSUPPORTED_TASK_TYPE",
                        f"taskType '{meta['taskType']}' not supported by the {self.cfg.label} "
                        f"(supported: {', '.join(self.cfg.supported_task_types) or 'none'})", msg)
            return
        if self.execute is None:
            self.reject(meta, "NO_EXECUTOR", f"{self.cfg.label} has no controller attached", msg)
            return
        if self.preflight_task is not None:
            try:
                reason = self.preflight_task(task, resume=False)
            except Exception as exc:
                reason = f"Contract preflight error: {exc}"
            if reason:
                self.counts["contractRejected"] += 1
                self.reject(meta, "CONTRACT_REJECTED", reason, msg)
                return

        if self.cfg.ack_on_receive:
            self.send_feedback(meta, "received")
        self._crash_point("after_received")
        # Start of executionDurationMs: right after `received` was handed to the producer.
        # Monotonic, so clock steps (NTP, manual changes) cannot distort the duration.
        meta["dispatchedMonoNs"] = time.monotonic_ns()
        with self.lock:
            self._drop_stale_in_flight()
            self.in_flight[meta["taskId"]] = meta
        # Persisted while the broker is still confirming `received` (no extra latency):
        # from here on a restart executes the task from the inbox, not from Kafka.
        self.inbox.add(message_id, task, meta)
        self._accept(message_id, msg)
        self._run(task, meta)

    def task_meta(self, task, consume_ns=None, partition=None, offset=None) -> dict:
        """What every feedback for `task` needs (env.task_meta plus eval block and Kafka position)."""
        meta = env.task_meta(task)
        meta.update({
            "projectId": meta["projectId"] or self.cfg.default_project_id,
            "eval": protocol.eval_block(task),
            "consumeNs": consume_ns,
            "partition": partition,
            "offset": offset,
            "dispatchedMonoNs": None,
        })
        return meta

    def _run(self, task, meta):
        try:
            self.execute(task, meta)
        except Exception as e:
            self.log(f"Executing {meta['taskId']} failed: {e}")
            with self.lock:
                self.in_flight.pop(meta["taskId"], None)
            self._finish(meta, "failed", message=f"Could not execute: {e}", error_code="EXEC_ERROR")

    def _finish(self, meta, status, **kw):
        """Final feedback for an inbox task; it leaves the inbox once the broker confirmed it."""
        message_id = meta.get("messageId")
        feedback = self.send_feedback(meta, status, on_delivered=lambda: self.inbox.remove(message_id), **kw)
        self._crash_point("after_final")
        return feedback

    def resume_pending(self):
        """Execute the inbox again after a (re)start: at-least-once execution. Returns the
        number of tasks handed to the controller again (0 or 1)."""
        self.resume_due = False
        entries = self.inbox.pending()
        if not entries:
            return 0
        self.log(f"Inbox: {len(entries)} task(s) accepted before the restart")
        now_ns = self.server_now_ns()
        candidates = []
        for entry in entries:
            task = entry["task"]
            meta = self.task_meta(task, entry.get("consumeNs"), entry.get("partition"), entry.get("offset"))
            expires_ns = protocol.expires_at_ns(task)
            if self.safety_stop:
                self.counts["refused"] += 1
                self._finish(meta, "failed", message=f"not re-executed: {self.cfg.label} is in a safety stop "
                             f"({self.safety_stop})", error_code="SAFETY_STOP")
            elif expires_ns is not None and now_ns > expires_ns:
                self.counts["expired"] += 1
                self._finish(meta, "failed", message="expired while the adapter was down, not executed",
                             error_code="EXPIRED")
            elif time.time_ns() - (entry.get("acceptedNs") or 0) > self.cfg.resume_max_age_s * 1e9:
                self._finish(meta, "failed", message="accepted too long before the restart, not executed",
                             error_code="STALE")
            elif self.preflight_task is not None and (
                reason := self._restart_preflight_error(task)):
                self.counts["contractReplayRejected"] += 1
                self._finish(meta, "failed", message=reason, error_code="REVALIDATION_REQUIRED")
            else:
                candidates.append((task, meta))
        if not candidates:
            return 0
        *older, (task, meta) = candidates
        for _, old in older:
            self.counts["preempted"] += 1
            self._finish(old, "failed", message=f"preempted by {meta['taskId']} (adapter restart)",
                         error_code="PREEMPTED")
        if self.execute is None:
            self._finish(meta, "failed", message=f"{self.cfg.label} has no controller attached",
                         error_code="NO_EXECUTOR")
            return 0
        self.counts["resumed"] += 1
        self.log(f"Re-executing {meta['taskId']} ({meta['messageId']}) after the restart")
        self.send_feedback(meta, "running", message="re-executed after adapter restart")
        meta["dispatchedMonoNs"] = time.monotonic_ns()
        with self.lock:
            self.in_flight[meta["taskId"]] = meta
        self._run(task, meta)
        return 1

    def _restart_preflight_error(self, task):
        """Never replay an admitted physical task without rerunning its local gate."""
        try:
            return self.preflight_task(task, resume=True) or ""
        except Exception as exc:
            return f"Contract restart preflight error: {exc}"

    def handle_command(self, raw: bytes):
        """One agent.command message (offset handling in handle_message)."""
        command = self._own(raw, "command")
        if command is None:
            return
        error = env.check_command(command)
        if error:
            self.log(f"Ignoring invalid command: {error}")
            return
        header, payload, _ = env.split(command)
        name = payload["command"]
        self.counts[f"command:{name}"] += 1
        self.log(f"[COMMAND] {name}" + (f" {payload['taskId']}" if payload.get("taskId") else ""))
        if name != "ping":
            if self.control is None:
                self.log(f"'{name}' is not supported by the {self.cfg.label} (no control attached)")
                return
            if name == "pause":
                self.paused = True
            elif name in ("resume", "stop"):
                self.paused = False
            try:
                self.control(payload, header)
            except Exception as e:
                self.log(f"Command {name} failed: {e}")
        self.publish_state(**env.reply_kwargs(command))

    def handle_safety(self, raw: bytes):
        """One agent.safety message addressed to this agent (offset handling in handle_message)."""
        message = self._own(raw, "safety message")
        if message is None:
            return
        header, payload, _ = env.split(message)
        if header.get("source") == self.cfg.source:
            return  # our own report
        error = env.check_safety(message)
        if error:
            self.log(f"Ignoring invalid safety message: {error}")
            return
        event = payload["event"]
        self.counts[f"safety:{event}"] += 1
        self.log(f"[SAFETY] {event} from {header['source']}" + (f": {payload['reason']}" if payload.get("reason") else ""))
        if event in STOP_EVENTS:
            self.safety_stop = event
        elif event == "release":
            self.safety_stop = None
        if self.on_safety is not None:
            try:
                self.on_safety(payload, header)
            except Exception as e:
                self.log(f"Safety handler failed: {e}")
        self.publish_state(**env.reply_kwargs(message))

    def reject(self, meta, error_code, message, msg=None):
        self.log(f"Rejected {meta['messageId']}: {message}")
        if meta["taskId"]:
            self.send_feedback(meta, "failed", message=message, error_code=error_code)
        self._accept(meta["messageId"], msg)

    def _accept(self, message_id, msg):
        self.seen.add(message_id)
        self._crash_point("after_persist")
        self._commit_after_delivery(msg)
        self._crash_point("after_commit")

    def _drop_stale_in_flight(self):
        """Forget tasks without a final report for in_flight_ttl_s (the controller lost them)."""
        cutoff = time.monotonic_ns() - int(self.cfg.in_flight_ttl_s * 1e9)
        for task_id in [t for t, m in self.in_flight.items() if (m["dispatchedMonoNs"] or 0) < cutoff]:
            meta = self.in_flight.pop(task_id, None)
            self.inbox.remove(meta.get("messageId"))

    # ------------------------------------------------------------ offsets
    def _store(self, msg):
        if msg is None or self.cfg.commit_mode != "received":
            return
        try:
            self.consumer.store_offsets(message=msg)
        except Exception as e:  # e.g. the partition was revoked meanwhile
            self.log(f"Could not store offset {msg.partition()}@{msg.offset()}: {e}")

    def _commit_after_delivery(self, msg):
        """Commit the task's offset once its feedback is confirmed by the broker."""
        if msg is None or self.cfg.commit_mode != "received":
            return
        warned = False
        while self.producer.flush(5) > 0 and self.running:
            if not warned:
                self.log("Broker has not confirmed the feedback yet; holding the offset commit")
                warned = True
        self._store(msg)
        try:
            self.consumer.commit(message=msg, asynchronous=True)
        except Exception as e:
            self.log(f"Offset commit failed (auto-commit retries): {e}")

    # ------------------------------------------------------------ feedback
    def controller_feedback(self, fb: dict, fallback_pose=None):
        """The controller's own status report ({taskId, status, progress?, message?,
        pose?, errorCode?, result?, extension?, agentId?}) -> complete agent.feedback.
        Returns the sent feedback, or None if it was not for this agent or had no taskId."""
        robot = fb.get("agentId") or fb.get("robotId")
        if robot and robot not in self.cfg.controller_ids:
            return None  # another robot's feedback on a shared topic
        task_id = str(fb.get("taskId") or "")
        if not task_id:
            self.log(f"Controller feedback without taskId: {fb}")
            return None

        status = protocol.normalize_status(fb.get("status"))
        if status not in env.FEEDBACK_STATUSES:
            self.log(f"Controller feedback with unknown status '{fb.get('status')}' for {task_id}")
            return None
        with self.lock:
            meta = self.in_flight.get(task_id)
            if status in protocol.TERMINAL:
                self.in_flight.pop(task_id, None)
        if meta is None:
            # Not handed over by this adapter (e.g. after a restart): send what the controller gave us.
            meta = {
                "taskId": task_id, "taskType": fb.get("taskType") if fb.get("taskType") in env.TASK_TYPES else None,
                "target": None, "messageId": fb.get("messageId"), "correlationId": fb.get("correlationId"),
                "projectId": fb.get("projectId") or self.cfg.default_project_id, "siteId": None,
                "eval": None, "consumeNs": None, "partition": None, "offset": None, "dispatchedMonoNs": None,
            }

        execution_ms = None
        if status in protocol.TERMINAL and meta.get("dispatchedMonoNs"):
            execution_ms = (time.monotonic_ns() - meta["dispatchedMonoNs"]) / 1e6
        report = self._finish if status in protocol.TERMINAL else self.send_feedback
        return report(
            meta, status,
            message=fb.get("message") or fb.get("error"),
            progress=fb.get("progress"),
            pose=fb.get("pose") or fallback_pose,
            error_code=fb.get("errorCode") or fb.get("error_code"),
            execution_ms=execution_ms,
            result=fb.get("result") if isinstance(fb.get("result"), dict) else None,
            extension=fb.get("extension") if isinstance(fb.get("extension"), dict) else None,
        )

    def send_feedback(self, meta, status, message=None, progress=None, pose=None, error_code=None,
                      execution_ms=None, duplicate=False, result=None, extension=None, on_delivered=None):
        ev = None
        if meta.get("eval"):
            ev = {k: v for k, v in meta["eval"].items() if k != "padding"}
            ev["tsConsumeNs"] = meta.get("consumeNs")
            ev["instrPartition"] = meta.get("partition")
            ev["instrOffset"] = meta.get("offset")
            if self.clock and self.clock.offset_ns is not None:
                ev["robotClockOffsetNs"] = self.clock.offset_ns
                ev["robotClockUncertaintyNs"] = self.clock.uncertainty_ns
            ev["tsFeedbackPublishNs"] = time.time_ns()
        feedback = env.feedback_message(
            meta, status, self.cfg.robot_id, self.cfg.source, agent_type=self.cfg.agent_type,
            message=message, progress=progress, pose=pose,
            error_code=error_code if status in protocol.TERMINAL else None,
            result=result, execution_duration_ms=execution_ms, duplicate=duplicate,
            extension=self.extension(extension, ev),
        )
        self.produce(self.cfg.topic_feedback, self.cfg.robot_id, feedback, consume_ns=meta.get("consumeNs"),
                     on_delivered=on_delivered)
        self.log(f"[FEEDBACK] {meta['taskId']} -> {status}{' (duplicate)' if duplicate else ''}")
        return feedback


def main():
    """Benchmark-only agent without ROS (extra consumers for scenario A3):
    acknowledges benchmark tasks and pings, answers everything else with failed.

      ROBOT_ID=bench-03 KAFKA_BROKER=host:19092 python agent_core.py
    """
    robot_id = (os.environ.get("ROBOT_ID") or "").strip()
    host = (os.environ.get("HOST_ADDRESS") or "").strip()
    broker = (os.environ.get("KAFKA_BROKER") or "").strip() or (
        f"{host}:{os.environ.get('KAFKA_PORT', '19092')}" if host else "")
    if not robot_id or not broker:
        raise SystemExit("Set ROBOT_ID and KAFKA_BROKER (or HOST_ADDRESS + KAFKA_PORT)")
    clock = ClockSync.from_env(host)
    if clock:
        clock.start(print)
    cfg = CoreConfig.from_env(robot_id, broker, f"agent_core/{robot_id}", label="benchmark agent",
                              supported_task_types=())
    core = AgentCore(cfg, execute=None, clock=clock).start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        core.stop()


if __name__ == "__main__":
    main()
