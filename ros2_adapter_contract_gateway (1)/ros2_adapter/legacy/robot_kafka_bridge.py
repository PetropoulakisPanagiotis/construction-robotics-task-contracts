"""Kafka <-> ROS2 bridge for one robot (crane, Husky, ...).

Replaces the kafka_ros2_bridge.py + ros2_kafka_bridge.py pair: because one
process handles both directions it remembers every instruction it forwarded
and can turn the controller's minimal ROS feedback ({taskId, status, guuid,
robotId}) into complete agent.feedback messages (feedback.v1.1 schema) that
link back to the instruction (instructionMessageId, correlationId) and carry
the timestamps needed for the pipeline evaluation.

  agent.instruction --(agentId == ROBOT_ID)--> ROS_COMMAND_TOPIC (raw JSON, unchanged)
  ROS_FEEDBACK_TOPIC --(robotId in ROS_ROBOT_IDS)--> agent.feedback

On consuming an instruction the bridge immediately publishes a `received`
feedback (command latency). Instructions with `eval.benchmark: true` are
acknowledged with `received` + `completed` without being forwarded to ROS
(pure messaging benchmarks, evaluation scenarios A and C).

Configuration (environment):
  ROBOT_ID            agentId this bridge serves, e.g. crane-01 / husky-01 (required)
  HOST_ADDRESS        Kafka host; broker = HOST_ADDRESS:19092 unless KAFKA_BROKER is set
  KAFKA_BROKER        bootstrap servers (overrides HOST_ADDRESS)
  KAFKA_GROUP_ID      consumer group, default ros2_bridge_<ROBOT_ID>
  KAFKA_OFFSET_RESET  latest (default) | earliest — only used when the group has no offset yet
  ROS_COMMAND_TOPIC   default /kafka_crane_commands
  ROS_FEEDBACK_TOPIC  default /robot_feedback
  ROS_ROBOT_IDS       comma list of robotId values in ROS feedback that belong to
                      this robot, default ROBOT_ID
  ACK_ON_RECEIVE      1 (default) publish a `received` feedback for every instruction
  BENCHMARK_ONLY      1 = run without ROS2 and acknowledge every instruction
                      (extra benchmark consumers for scenario A3)
  EVAL_CLOCK_URL      e.g. http://<orchestrator>:8080/eval/clock — when set, the
                      clock offset to the evaluation service is measured every
                      CLOCK_SYNC_S seconds (default 60) and sent with each feedback.
                      Measurements less precise than CLOCK_MAX_UNCERTAINTY_MS
                      (default 25) are discarded.
"""
import http.client
import json
import os
import threading
import time
import urllib.parse
import uuid
from datetime import datetime, timezone

from confluent_kafka import Consumer, Producer

ROBOT_ID = os.environ.get("ROBOT_ID", "").strip()
KAFKA_BROKER = os.environ.get("KAFKA_BROKER") or f"{os.environ.get('HOST_ADDRESS', 'localhost')}:19092"
KAFKA_TOPIC_INSTRUCTION = os.environ.get("KAFKA_TOPIC_INSTRUCTION", "agent.instruction")
KAFKA_TOPIC_FEEDBACK = os.environ.get("KAFKA_TOPIC_FEEDBACK", "agent.feedback")
KAFKA_GROUP_ID = os.environ.get("KAFKA_GROUP_ID") or f"ros2_bridge_{ROBOT_ID}"
KAFKA_OFFSET_RESET = os.environ.get("KAFKA_OFFSET_RESET", "latest")
ROS_COMMAND_TOPIC = os.environ.get("ROS_COMMAND_TOPIC", "/kafka_crane_commands")
ROS_FEEDBACK_TOPIC = os.environ.get("ROS_FEEDBACK_TOPIC", "/robot_feedback")
ROS_ROBOT_IDS = {
    s.strip() for s in os.environ.get("ROS_ROBOT_IDS", ROBOT_ID).split(",") if s.strip()
}
ACK_ON_RECEIVE = os.environ.get("ACK_ON_RECEIVE", "1") == "1"
BENCHMARK_ONLY = os.environ.get("BENCHMARK_ONLY", "0") == "1"
EVAL_CLOCK_URL = os.environ.get("EVAL_CLOCK_URL", "").strip()
CLOCK_SYNC_S = float(os.environ.get("CLOCK_SYNC_S", "60"))
CLOCK_MAX_UNCERTAINTY_MS = float(os.environ.get("CLOCK_MAX_UNCERTAINTY_MS", "25"))
SOURCE = "ros2_bridge"
IN_FLIGHT_TTL_S = 3600

STATUS_ALIASES = {
    "executing": "running", "in_progress": "running", "in-progress": "running", "started": "running",
    "done": "completed", "success": "completed", "succeeded": "completed", "finished": "completed",
    "error": "failed", "fail": "failed", "aborted": "failed", "rejected": "failed",
}
TERMINAL = ("completed", "failed")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def normalize_status(raw) -> str:
    s = str(raw or "").strip().lower()
    return STATUS_ALIASES.get(s, s)


class ClockSync:
    """Offset of the local clock to the evaluation service (NTP-style over HTTP).

    offset_ns = server_time - local_time, from the sample with the shortest
    round trip; uncertainty_ns = half that round trip.
    """

    def __init__(self, url, samples=8):
        self.url = url
        self.samples = samples
        self.offset_ns = None
        self.uncertainty_ns = None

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
        if uncertainty_ns > CLOCK_MAX_UNCERTAINTY_MS * 1e6:
            raise RuntimeError(
                f"offset {offset_ns / 1e6:+.2f} ms rejected, uncertainty ±{uncertainty_ns / 1e6:.2f} ms "
                f"> {CLOCK_MAX_UNCERTAINTY_MS:g} ms; keeping the previous offset"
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
            time.sleep(CLOCK_SYNC_S)


class RobotBridge:
    """Kafka side of the bridge; independent of ROS so it can run in BENCHMARK_ONLY mode."""

    def __init__(self, forward_to_ros=None, log=print):
        self.forward_to_ros = forward_to_ros
        self.log = log
        self.in_flight = {}  # taskId -> instruction metadata
        self.lock = threading.Lock()
        self.running = True
        self.clock = ClockSync(EVAL_CLOCK_URL) if EVAL_CLOCK_URL else None

        self.producer = Producer({
            "bootstrap.servers": KAFKA_BROKER,
            "client.id": f"ros2-bridge-{ROBOT_ID}",
            "acks": "all",
            "enable.idempotence": True,
            "linger.ms": 0,
        })
        self.consumer = Consumer({
            "bootstrap.servers": KAFKA_BROKER,
            "group.id": KAFKA_GROUP_ID,
            "auto.offset.reset": KAFKA_OFFSET_RESET,
            "enable.auto.commit": True,
        })

    def start(self):
        if self.clock:
            threading.Thread(target=self.clock.run_forever, args=(self.log,), daemon=True).start()
        self.consumer.subscribe([KAFKA_TOPIC_INSTRUCTION])
        threading.Thread(target=self.consume_loop, daemon=True).start()
        threading.Thread(target=self.cleanup_loop, daemon=True).start()

    def stop(self):
        self.running = False
        try:
            self.producer.flush(5)
        finally:
            self.consumer.close()

    # ---------------------------------------------------------------- Kafka -> ROS
    def consume_loop(self):
        while self.running:
            msg = self.consumer.poll(0.1)
            consume_ns = time.time_ns()
            if msg is None:
                continue
            if msg.error():
                self.log(f"Kafka error: {msg.error()}")
                continue
            try:
                self.handle_instruction(msg, consume_ns)
            except Exception as e:
                self.log(f"Failed to handle instruction: {e}")

    def handle_instruction(self, msg, consume_ns):
        raw = msg.value() or b""
        try:
            instr = json.loads(raw.decode("utf-8"))
        except Exception:
            self.log("Skipping non-JSON instruction")
            return
        if not isinstance(instr, dict) or instr.get("agentId") != ROBOT_ID:
            return

        ev = instr.get("eval") if isinstance(instr.get("eval"), dict) else None
        meta = {
            "taskId": str(instr.get("taskId") or ""),
            "guuid": str(instr.get("guuid") or ""),
            "command": str(instr.get("command") or ""),
            "messageId": instr.get("messageId"),
            "correlationId": instr.get("correlationId") or "",
            "projectId": instr.get("projectId"),
            "siteId": instr.get("siteId"),
            "eval": ev,
            "consumeNs": consume_ns,
            "partition": msg.partition(),
            "offset": msg.offset(),
            "dispatchedNs": None,
        }
        self.log(f"[INSTRUCTION] {meta['taskId']} {meta['command']} (p{msg.partition()} @ {msg.offset()})")

        if ACK_ON_RECEIVE:
            self.send_feedback(meta, "received")

        if BENCHMARK_ONLY or (ev and ev.get("benchmark")):
            self.send_feedback(meta, "completed", execution_ms=0.0)
            return

        if self.forward_to_ros is None:
            self.send_feedback(meta, "failed", message="ROS2 not available", error_code="NO_ROS")
            return

        meta["dispatchedNs"] = time.time_ns()
        with self.lock:
            self.in_flight[meta["taskId"]] = meta
        self.forward_to_ros(raw.decode("utf-8"))

    # ---------------------------------------------------------------- ROS -> Kafka
    def handle_ros_feedback(self, data: str):
        try:
            fb = json.loads(data)
        except json.JSONDecodeError:
            self.log(f"ROS feedback is not valid JSON: {data}")
            return
        if not isinstance(fb, dict):
            return
        robot = fb.get("robotId") or fb.get("agentId")
        if robot and ROS_ROBOT_IDS and robot not in ROS_ROBOT_IDS:
            return  # another robot's feedback on a shared topic
        task_id = str(fb.get("taskId") or "")
        if not task_id:
            self.log(f"ROS feedback without taskId: {data}")
            return

        status = normalize_status(fb.get("status"))
        with self.lock:
            meta = self.in_flight.get(task_id)
            if status in TERMINAL:
                self.in_flight.pop(task_id, None)
        if meta is None:
            # Not dispatched by this bridge (e.g. after a restart): forward what we have.
            meta = {
                "taskId": task_id, "guuid": str(fb.get("guuid") or ""),
                "command": str(fb.get("command") or "unknown"), "messageId": None,
                "correlationId": "", "projectId": None, "siteId": None, "eval": None,
                "consumeNs": None, "partition": None, "offset": None, "dispatchedNs": None,
            }

        execution_ms = None
        if status in TERMINAL and meta["dispatchedNs"]:
            execution_ms = (time.time_ns() - meta["dispatchedNs"]) / 1e6
        self.send_feedback(
            meta, status,
            message=fb.get("message") or fb.get("error"),
            progress=fb.get("progress"),
            error_code=fb.get("errorCode") or fb.get("error_code"),
            execution_ms=execution_ms,
            guuid=fb.get("guuid"),
        )

    def send_feedback(self, meta, status, message=None, progress=None, error_code=None,
                      execution_ms=None, guuid=None):
        feedback = {
            "taskId": meta["taskId"],
            "agentId": ROBOT_ID,
            "guuid": guuid or meta["guuid"] or "unknown",
            "command": meta["command"] or "unknown",
            "status": status,
            "timestamp": utc_now_iso(),
            "messageId": str(uuid.uuid4()),
            "correlationId": meta["correlationId"],
            "source": SOURCE,
        }
        if meta["messageId"]:
            feedback["instructionMessageId"] = meta["messageId"]
        for key in ("projectId", "siteId"):
            if meta.get(key):
                feedback[key] = meta[key]
        if message:
            feedback["message"] = str(message)
        if progress is not None:
            feedback["progress"] = round(float(progress), 3)
        if execution_ms is not None:
            feedback["executionDurationMs"] = round(execution_ms, 3)
        if status in TERMINAL:
            feedback["errorCode"] = str(error_code) if error_code else None

        if meta["eval"]:
            ev = {k: v for k, v in meta["eval"].items() if k != "padding"}
            ev["tsConsumeNs"] = meta["consumeNs"]
            ev["instrPartition"] = meta["partition"]
            ev["instrOffset"] = meta["offset"]
            if self.clock and self.clock.offset_ns is not None:
                ev["robotClockOffsetNs"] = self.clock.offset_ns
                ev["robotClockUncertaintyNs"] = self.clock.uncertainty_ns
            feedback["eval"] = ev
            ev["tsFeedbackPublishNs"] = time.time_ns()

        self.producer.produce(
            KAFKA_TOPIC_FEEDBACK,
            key=ROBOT_ID.encode("utf-8"),
            value=json.dumps(feedback).encode("utf-8"),
        )
        self.producer.poll(0)
        self.log(f"[FEEDBACK] {meta['taskId']} -> {status}")

    def cleanup_loop(self):
        while self.running:
            time.sleep(60)
            cutoff = time.time_ns() - IN_FLIGHT_TTL_S * 1_000_000_000
            with self.lock:
                for task_id in [t for t, m in self.in_flight.items() if (m["dispatchedNs"] or 0) < cutoff]:
                    self.in_flight.pop(task_id, None)


def run_benchmark_only():
    bridge = RobotBridge()
    bridge.start()
    print(f"Benchmark bridge for '{ROBOT_ID}' on {KAFKA_BROKER} (no ROS2)")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        bridge.stop()


def run_ros():
    import rclpy
    import rclpy.node
    from std_msgs.msg import String

    class RobotKafkaBridgeNode(rclpy.node.Node):
        def __init__(self):
            super().__init__(f"robot_kafka_bridge_{ROBOT_ID.replace('-', '_')}")
            self.publisher = self.create_publisher(String, ROS_COMMAND_TOPIC, 10)
            self.bridge = RobotBridge(forward_to_ros=self.publish_command, log=self.get_logger().info)
            self.create_subscription(String, ROS_FEEDBACK_TOPIC, self.on_feedback, 10)
            self.bridge.start()
            self.get_logger().info(
                f"Bridge for '{ROBOT_ID}': {KAFKA_TOPIC_INSTRUCTION} -> {ROS_COMMAND_TOPIC}, "
                f"{ROS_FEEDBACK_TOPIC} -> {KAFKA_TOPIC_FEEDBACK} (broker {KAFKA_BROKER})"
            )

        def publish_command(self, data):
            self.publisher.publish(String(data=data))

        def on_feedback(self, msg):
            self.bridge.handle_ros_feedback(msg.data)

        def destroy_node(self):
            self.bridge.stop()
            super().destroy_node()

    rclpy.init()
    node = RobotKafkaBridgeNode()
    try:
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        node.destroy_node()
        rclpy.shutdown()


def main():
    if not ROBOT_ID:
        raise SystemExit("ROBOT_ID must be set (e.g. crane-01 or husky-01)")
    if BENCHMARK_ONLY:
        run_benchmark_only()
    else:
        run_ros()


if __name__ == "__main__":
    main()
