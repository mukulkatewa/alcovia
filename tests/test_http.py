"""End to end over a real socket, the way the grading script will call the service."""

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

from app.server import make_handler


@pytest.fixture
def base_url(store):
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(store))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def request(url, method="GET", body=None, raw=None):
    payload = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(url, data=payload, method=method, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as resp:
            return resp.status, resp.headers["Content-Type"], json.loads(resp.read())
    except urllib.error.HTTPError as err:
        return err.code, err.headers["Content-Type"], json.loads(err.read())


def test_full_sequence_over_http(base_url, monkeypatch):
    monkeypatch.setenv("QUIET", "1")
    status, ctype, body = request(f"{base_url}/tools")
    assert status == 200 and ctype.startswith("application/json") and len(body["data"]["tools"]) == 8

    move = {"caller_id": "P014", "role": "parent",
            "args": {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"}}
    status, _, body = request(f"{base_url}/tools/reschedule_session", "POST", move)
    assert status == 200 and body["data"]["session"]["start"] == "2026-12-28T17:30:00+05:30"

    listing = {"caller_id": "ST014", "role": "teen", "args": {"student_id": "ST014", "status": "upcoming"}}
    _, _, body = request(f"{base_url}/tools/list_sessions", "POST", listing)
    assert [s["session_id"] for s in body["data"]["sessions"]] == ["S067", "S005"]

    status, _, body = request(f"{base_url}/reset", "POST")
    assert status == 200 and body == {"ok": True, "data": {"reset": True}}
    _, _, body = request(f"{base_url}/tools/list_sessions", "POST", listing)
    assert body["data"]["sessions"][1]["start"] == "2026-12-29T16:30:00+05:30"


def test_errors_over_http_keep_the_envelope(base_url, monkeypatch):
    monkeypatch.setenv("QUIET", "1")
    status, _, body = request(f"{base_url}/tools/get_roadmap", "POST",
                              {"caller_id": "P001", "role": "parent", "args": {"student_id": "ST002"}})
    assert status == 403 and body["ok"] is False and body["error"]["code"] == "forbidden"
    status, _, body = request(f"{base_url}/tools/get_roadmap", "POST", raw=b"{oops")
    assert status == 400 and body["error"]["code"] == "invalid_request"
    status, _, body = request(f"{base_url}/tools/get_roadmap", "POST", raw=b"")
    assert status == 400 and body["error"]["code"] == "invalid_request"
