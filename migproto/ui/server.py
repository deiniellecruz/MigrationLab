"""Stdlib HTTP server for the run viewer. Read-only: it answers GET requests and nothing else.

It serves static files and JSON from the evidence store and run directories. It runs no SQL
against application databases, starts no reviews or application servers, and calls no model.
"""

import json
import re
import threading
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from urllib.parse import parse_qs, urlparse

from ..memory import query, store
from . import labels, tools

STATIC = Path(__file__).resolve().parent / "static"
CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8"}
RUN_ID = re.compile(r"\w[\w.-]*\Z")


def make_handler(conn, lock, runs_root=None):
    runs_root = Path(runs_root) if runs_root is not None else store.ROOT / "runs"

    def run_dir(run_id):
        path = (runs_root / run_id).resolve()
        return path if path.parent == runs_root.resolve() and path.is_dir() else None

    def api(path, params):
        p = lambda name: (params.get(name) or [None])[0]
        if path.startswith("/api/runs/") and path.endswith("/tools"):
            run_id = path.removeprefix("/api/runs/").removesuffix("/tools").rstrip("/")
            if not RUN_ID.match(run_id):
                raise KeyError(path)
            path_ = run_dir(run_id)
            return {"run_id": run_id, **(tools.run_tools(path_) if path_ else
                    {"schema_profile": None, "attempts": []})}
        with lock:
            if path == "/api/runs":
                return {"runs": query.list_runs(conn)}
            if path == "/api/run":
                run = query.run_detail(conn, p("id"))
                for attempt in run["attempts"] if run else ():
                    attempt["rollout"] = labels.rollout(attempt)
                return run
            if path == "/api/matrix":
                matrix = query.matrix(conn, p("run"), p("attempt"))
                for row in matrix["rows"]:
                    row["label"] = labels.path_label(row["path"], row["ops"])
                return matrix
            if path == "/api/observation":
                return query.get_observation(conn, p("id"))
            if path == "/api/history":
                return {"check_name": p("check"), "rows": query.check_history(conn, p("check"))}
        raise KeyError(path)

    class Handler(BaseHTTPRequestHandler):
        def _send(self, status, body: bytes, ctype):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status, obj):
            self._send(status, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"),
                       "application/json; charset=utf-8")

        def do_GET(self):
            url = urlparse(self.path)
            if url.path.startswith("/api/"):
                try:
                    result = api(url.path, parse_qs(url.query))
                except KeyError:
                    return self._json(404, {"error": "unknown endpoint"})
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)})
                if result is None:
                    return self._json(404, {"error": "not found"})
                return self._json(200, result)
            name = "index.html" if url.path in ("", "/") else url.path.lstrip("/")
            target = STATIC / name
            # Only plain files directly inside static/ (no traversal).
            if "/" in name or "\\" in name or not target.is_file():
                return self._send(404, b"not found", "text/plain")
            self._send(200, target.read_bytes(),
                       CONTENT_TYPES.get(target.suffix, "application/octet-stream"))

        def log_message(self, fmt, *args):
            pass

    return Handler


class LocalHTTPServer(ThreadingHTTPServer):
    # Finish requests before closing the SQLite connection. Incomplete HTTP requests time
    # out, so an idle client cannot keep the server open after Ctrl+C.
    daemon_threads = False

    def get_request(self):
        request, address = super().get_request()
        request.settimeout(2)
        return request, address

    def server_bind(self):
        # HTTPServer.server_bind also looks up the machine name, which can take over
        # 30 seconds on macOS. Nothing here uses that name.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def serve(host="127.0.0.1", port=8765, db=None, runs_root=None) -> None:
    """Load finished runs from examples/ and `runs_root` (default runs/), then serve them."""
    runs_root = Path(runs_root) if runs_root is not None else store.ROOT / "runs"
    with ExitStack() as cleanup:
        conn = store.connect(db)
        cleanup.callback(conn.close)
        ingested = store.ingest_all(conn, sources=(store.ROOT / "examples", runs_root))
        handler = make_handler(conn, threading.Lock(), runs_root)
        server = cleanup.enter_context(LocalHTTPServer((host, port), handler))
        print(f"evidence store: {db or store.DEFAULT_DB} ({len(ingested)} runs ingested)")
        print(f"Recorded runs: http://{host}:{port}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
