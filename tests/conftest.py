import json
from pathlib import Path

import pytest

from app.server import handle
from app.store import Store

DATA = Path(__file__).resolve().parent.parent / "data"

# Who may act for whom, written out by hand from the data files, NOT derived from
# app code, so the tests are an independent check of the access rules.
ACCESS = {
    **{f"ST{n:03d}": {f"ST{n:03d}"} for n in range(1, 16)},
    "P001": {"ST001"}, "P002": {"ST002"}, "P003": {"ST003"}, "P004": {"ST005", "ST006"},
    "P005": {"ST004"}, "P006": {"ST008"}, "P007": {"ST008"}, "P008": {"ST007"},
    "P009": {"ST009"}, "P010": {"ST010"}, "P011": {"ST011"}, "P012": {"ST012"},
    "P013": {"ST013"}, "P014": {"ST014"}, "P015": {"ST015"},
    "C01": {"ST001", "ST002", "ST005", "ST008", "ST012"},
    "C02": {"ST003", "ST006", "ST009", "ST011", "ST014"},
    "C03": {"ST004", "ST007", "ST010", "ST013", "ST015"},
}
ALL_STUDENTS = {f"ST{n:03d}" for n in range(1, 16)}


def role_of(caller_id: str) -> str:
    return {"S": "teen", "P": "parent", "C": "coach"}[caller_id[0]]


@pytest.fixture
def store(tmp_path):
    return Store(DATA, tmp_path / "actions_log.jsonl")


@pytest.fixture
def raw(store):
    """Send any body to any path; returns (http_status, envelope)."""
    def _raw(method: str, path: str, body=None):
        payload = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else b""
        return handle(store, method, path, payload)
    return _raw


@pytest.fixture
def call(raw):
    """call(tool, caller_id, **args) -> envelope. The role is inferred from the id unless role= is given."""
    def _call(tool: str, caller_id: str, role: str = None, **args):
        body = {"caller_id": caller_id, "role": role or role_of(caller_id), "args": args}
        return raw("POST", f"/tools/{tool}", body)[1]
    return _call


def data(envelope: dict) -> dict:
    assert envelope["ok"] is True, envelope
    return envelope["data"]


def error(envelope: dict, code: str) -> str:
    assert envelope["ok"] is False, envelope
    assert envelope["error"]["code"] == code, envelope
    assert envelope["error"]["message"], envelope
    return envelope["error"]["message"]


def log_lines(store) -> list:
    if not store.log_path.exists():
        return []
    return [json.loads(line) for line in store.log_path.read_text().splitlines() if line.strip()]
