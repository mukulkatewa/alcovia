"""The published contract: sample calls, envelope shape, GET /tools, reset."""

import json

import pytest

from conftest import DATA, data, error, log_lines

SAMPLES = json.loads((DATA / "sample_calls.json").read_text())


@pytest.mark.parametrize("sample", SAMPLES, ids=[s["tool"] for s in SAMPLES])
def test_every_sample_call_reproduces_exactly(raw, sample):
    status, body = raw("POST", f"/tools/{sample['tool']}", sample["request"])
    assert status == 200
    assert body == sample["response"]


def test_get_tools_lists_all_eight_with_schema_and_model_facing_description(raw):
    status, body = raw("GET", "/tools")
    tools = data(body)["tools"]
    assert status == 200
    assert [t["name"] for t in tools] == [
        "list_students", "get_roadmap", "list_sessions", "get_progress",
        "search_faqs", "reschedule_session", "escalate_to_coach", "log_feedback"]
    for tool in tools:
        schema = tool["input_schema"]
        assert schema["type"] == "object" and schema["additionalProperties"] is False
        assert len(tool["description"]) > 150, tool["name"]
        for name, prop in schema["properties"].items():
            assert prop.get("description"), f"{tool['name']}.{name} has no description"
        for code in ("forbidden", "not_found", "invalid_request", "needs_clarification"):
            assert code in tool["description"], f"{tool['name']} does not explain {code}"


def test_tool_descriptions_state_the_reschedule_rules_up_front(raw):
    tools = {t["name"]: t for t in data(raw("GET", "/tools")[1])["tools"]}
    text = tools["reschedule_session"]["description"]
    for rule in ("12 hours", "3 reschedules", "winter break", "clash"):
        assert rule in text


def test_unknown_tool_is_not_found(raw):
    status, body = raw("POST", "/tools/delete_student", {"caller_id": "P001", "role": "parent", "args": {}})
    error(body, "not_found")
    assert status == 404


@pytest.mark.parametrize("payload", [b"{not json", b"", b"[1,2]", b'"text"', b"\xff\xfe"])
def test_malformed_body_is_invalid_request_in_the_envelope(raw, payload):
    status, body = raw("POST", "/tools/list_students", payload)
    error(body, "invalid_request")
    assert status == 400


def test_args_must_be_an_object(call, raw):
    body = raw("POST", "/tools/list_students", {"caller_id": "P001", "role": "parent", "args": ["x"]})[1]
    error(body, "invalid_request")


def test_missing_args_is_treated_as_empty(raw):
    body = raw("POST", "/tools/list_students", {"caller_id": "P001", "role": "parent"})[1]
    assert [s["student_id"] for s in data(body)["students"]] == ["ST001"]


def test_root_lists_the_endpoints_for_people_opening_the_link(raw):
    status, body = raw("GET", "/")
    assert status == 200 and "POST /tools/<tool_name>" in data(body)["endpoints"]


def test_unknown_endpoint_and_wrong_method_use_the_envelope(raw):
    error(raw("GET", "/nope")[1], "not_found")
    error(raw("GET", "/tools/list_students")[1], "invalid_request")
    error(raw("GET", "/reset")[1], "invalid_request")


def test_error_http_status_mirrors_the_code(raw):
    assert raw("POST", "/tools/get_roadmap", {"caller_id": "P001", "role": "parent",
                                               "args": {"student_id": "ST002"}})[0] == 403
    assert raw("POST", "/tools/get_roadmap", {"caller_id": "P004", "role": "parent", "args": {}})[0] == 422


def test_reset_restores_sessions_and_empties_the_action_log(call, raw, store):
    data(call("reschedule_session", "P014", session_id="S005", new_datetime="2026-12-28T17:30:00+05:30"))
    data(call("log_feedback", "ST010", text="Too fast."))
    assert len(log_lines(store)) == 2

    assert data(raw("POST", "/reset")[1]) == {"reset": True}
    assert log_lines(store) == []
    sessions = data(call("list_sessions", "P014", student_id="ST014", status="upcoming"))["sessions"]
    assert {s["session_id"]: s["start"] for s in sessions}["S005"] == "2026-12-29T16:30:00+05:30"
    # Counters restart, so ids are predictable after a reset.
    assert data(call("log_feedback", "ST010", text="Too fast."))["feedback"]["feedback_id"] == "FB-0001"
