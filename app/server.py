"""HTTP layer: routing and the response envelope, nothing else. Standard library only.

  GET  /tools               tool list with descriptions and JSON schemas
  POST /tools/<tool_name>   call a tool
  POST /reset               restore the original data and clear the action log
  GET  /health              liveness check
  GET  /                    short index of the endpoints (for people opening the link)
"""

import json
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .errors import HTTP_STATUS, INVALID_REQUEST, NOT_FOUND, ToolError
from .registry import call_tool, describe_tools
from .store import Store

ROOT = Path(__file__).resolve().parent.parent
MAX_BODY = 64 * 1024


INDEX = {
    "service": "Alcovia assistant tool layer",
    "endpoints": {
        "GET /tools": "the eight tools, with descriptions and JSON schemas",
        "POST /tools/<tool_name>": "call a tool: {\"caller_id\", \"role\", \"args\"}",
        "POST /reset": "restore the original data and clear the action log",
        "GET /health": "liveness check",
    },
    "example": {
        "request": "POST /tools/list_students",
        "body": {"caller_id": "P001", "role": "parent", "args": {}},
    },
    "source": "https://github.com/mukulkatewa/alcovia",
}


def ok(data) -> tuple[int, dict]:
    return 200, {"ok": True, "data": data}


def fail(code: str, message: str) -> tuple[int, dict]:
    return HTTP_STATUS[code], {"ok": False, "error": {"code": code, "message": message}}


def handle(store: Store, method: str, path: str, raw_body: bytes) -> tuple[int, dict]:
    """Route one request. Pure function of its inputs, so tests can call it directly."""
    path = path.split("?", 1)[0].rstrip("/") or "/"
    try:
        if path == "/tools" and method == "GET":
            return ok({"tools": describe_tools()})
        if path == "/" and method == "GET":
            return ok(INDEX)
        if path == "/health" and method == "GET":
            return ok({"status": "up", "now": store.now.isoformat()})
        if path == "/reset" and method == "POST":
            store.reset()
            return ok({"reset": True})
        if path.startswith("/tools/") and method == "POST":
            try:
                body = json.loads(raw_body.decode("utf-8") or "null")
            except (UnicodeDecodeError, json.JSONDecodeError):
                return fail(INVALID_REQUEST, "The request body is not valid JSON.")
            return ok(call_tool(store, path[len("/tools/"):], body))
        if path in ("/tools", "/reset", "/health") or path.startswith("/tools/"):
            return fail(INVALID_REQUEST, f"Method {method} is not supported on {path}.")
        return fail(NOT_FOUND, f"No endpoint at {path}.")
    except ToolError as err:
        return fail(err.code, err.message)


def make_handler(store: Store):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _respond(self, method: str) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                status, payload = fail(INVALID_REQUEST, "The request body is too large.")
                self.close_connection = True
            else:
                raw = self.rfile.read(length) if length else b""
                try:
                    status, payload = handle(store, method, self.path, raw)
                except Exception as exc:  # never return a stack trace or a non-envelope body
                    # error.code must be one of the four documented codes; none means
                    # "server fault", so HTTP 500 carries that meaning instead.
                    self.log_error("internal error: %r", exc)
                    status, payload = 500, {"ok": False, "error": {
                        "code": INVALID_REQUEST, "message": "Internal error while handling the request."}}
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._respond("GET")

        def do_POST(self):
            self._respond("POST")

        def do_PUT(self):
            self._respond("PUT")

        def do_DELETE(self):
            self._respond("DELETE")

        def log_message(self, fmt, *args):
            if os.environ.get("QUIET") != "1":
                super().log_message(fmt, *args)

    return Handler


def main() -> None:
    data_dir = Path(os.environ.get("DATA_DIR", ROOT / "data"))
    log_path = Path(os.environ.get("ACTIONS_LOG", ROOT / "actions_log.jsonl"))
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8000"))

    store = Store(data_dir, log_path)
    for warning in store.warnings:
        print(f"[data] {warning}", file=sys.stderr)
    server = ThreadingHTTPServer((host, port), make_handler(store))
    print(f"Alcovia tool service on http://{host}:{port}  (now = {store.now.isoformat()})", file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
