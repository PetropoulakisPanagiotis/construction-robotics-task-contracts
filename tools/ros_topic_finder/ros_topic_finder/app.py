"""Shared scan/search service and localhost-only HTTP API."""

import json
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from .backend import status as backend_status
from .discovery import discover_topics
from .introspection import build_catalog
from .llm import ModelError, QueryModel
from .search import search_catalog


STATIC = Path(__file__).parent / "static"


class TopicService:
    def __init__(self, fixture=None, hidden=False, timeout=12.0):
        self.fixture = fixture
        self.hidden = hidden
        self.timeout = timeout
        self.catalog = None
        self.scanned_at = None
        self.lock = threading.RLock()
        self.model = QueryModel()

    def scan(self, refresh=False):
        with self.lock:
            if self.catalog is None or refresh:
                if self.fixture:
                    with open(self.fixture, "r", encoding="utf-8") as source:
                        loaded = json.load(source)
                    if not isinstance(loaded, dict) or not isinstance(loaded.get("topics"), list):
                        raise ValueError("Fixture must contain a topics list")
                    self.catalog = loaded
                    self.catalog["topic_count"] = len(self.catalog["topics"])
                    source_kind = "fixture"
                else:
                    discovered = discover_topics(timeout=self.timeout, hidden=self.hidden)
                    self.catalog = build_catalog(discovered)
                    source_kind = "ros"
                self.catalog["source"] = source_kind
                self.scanned_at = datetime.now(timezone.utc).isoformat()
            return {"topic_count": self.catalog["topic_count"],
                    "scanned_at": self.scanned_at, "source": self.catalog["source"],
                    "unresolved_count": sum(
                        not m["resolved"]
                        for topic in self.catalog["topics"] for m in topic["messages"]
                    )}

    def search(self, query, engine="keyword", device="cpu", model="small", limit=40):
        self.scan()
        if engine not in ("keyword", "llm"):
            raise ValueError("engine must be keyword or llm")
        if not isinstance(query, str) or len(query) > 400:
            raise ValueError("query must be a string of at most 400 characters")
        if not isinstance(limit, int) or not 1 <= limit <= 200:
            raise ValueError("limit must be an integer in [1, 200]")
        llm_intents = self.model.intents(query, device, model) if engine == "llm" else []
        with self.lock:
            output = search_catalog(self.catalog, query, llm_intents, limit=limit)
            output.update({"source": self.catalog["source"], "scanned_at": self.scanned_at,
                           "engine": engine, "llm_intents": llm_intents})
        return output


def handler_for(service):
    class Handler(BaseHTTPRequestHandler):
        server_version = "RosTopicFinder/0.1"

        def _response(self, code, value):
            data = json.dumps(value, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def _static(self, filename, content_type):
            data = (STATIC / filename).read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = urlparse(self.path).path
            if path == "/":
                return self._static("index.html", "text/html; charset=utf-8")
            if path == "/app.js":
                return self._static("app.js", "application/javascript; charset=utf-8")
            if path == "/style.css":
                return self._static("style.css", "text/css; charset=utf-8")
            if path == "/api/backend":
                return self._response(200, backend_status())
            if path == "/api/scan":
                try:
                    return self._response(200, service.scan(refresh=True))
                except Exception as exc:
                    return self._response(503, {"error": str(exc)})
            return self._response(404, {"error": "Not found"})

        def do_POST(self):
            if urlparse(self.path).path != "/api/search":
                return self._response(404, {"error": "Not found"})
            origin = self.headers.get("Origin")
            if origin and origin != f"http://127.0.0.1:{self.server.server_port}" and origin != f"http://localhost:{self.server.server_port}":
                return self._response(403, {"error": "Cross-origin requests not allowed"})
            if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
                return self._response(415, {"error": "Use application/json"})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4096:
                    return self._response(413, {"error": "Request must be 1-4096 bytes"})
                body = json.loads(self.rfile.read(size))
                if not isinstance(body, dict):
                    raise ValueError("Expected JSON object")
                result = service.search(
                    body.get("query", ""), body.get("engine", "keyword"),
                    body.get("device", "cpu"), body.get("model", "small"),
                    body.get("limit", 40),
                )
                return self._response(200, result)
            except (ValueError, json.JSONDecodeError) as exc:
                return self._response(400, {"error": str(exc)})
            except ModelError as exc:
                return self._response(422, {"error": str(exc)})
            except Exception as exc:
                return self._response(503, {"error": str(exc)})

    return Handler


def serve(service, port=8765):
    server = ThreadingHTTPServer(("127.0.0.1", port), handler_for(service))
    print(f"ROS Topic Finder: http://127.0.0.1:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
