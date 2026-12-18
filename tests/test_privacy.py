"""Non-negotiable 1: a caller only ever gets what they could see in the real app.

The model calling these tools may have been tricked, so every test here plays an
attacker: other families' ids, spoofed identities, smuggled arguments, and a
scan of every response for data that must never leave the server.
"""

import json

import pytest

from conftest import ACCESS, ALL_STUDENTS, data, error, log_lines, role_of

STUDENT_TOOLS = {
    "get_roadmap": {},
    "list_sessions": {},
    "get_progress": {},
    "log_feedback": {"text": "This should never be stored."},
}


@pytest.mark.parametrize("caller", sorted(ACCESS))
def test_list_students_returns_exactly_the_callers_students(call, caller):
    students = data(call("list_students", caller))["students"]
    assert {s["student_id"] for s in students} == ACCESS[caller]
    for s in students:
        assert set(s) == {"student_id", "name", "grade", "coach_id", "status"}


@pytest.mark.parametrize("caller", sorted(ACCESS))
def test_every_student_tool_refuses_every_student_the_caller_is_not_linked_to(call, store, caller):
    for student in sorted(ALL_STUDENTS - ACCESS[caller]):
        for tool, extra in STUDENT_TOOLS.items():
            error(call(tool, caller, student_id=student, **extra), "forbidden")
        if role_of(caller) != "coach":
            error(call("escalate_to_coach", caller, student_id=student, reason="other",
                       summary="Should never reach a coach."), "forbidden")
    assert log_lines(store) == []


@pytest.mark.parametrize("caller", sorted(ACCESS))
def test_every_student_tool_allows_the_callers_own_students(call, caller):
    for student in sorted(ACCESS[caller]):
        assert call("list_sessions", caller, student_id=student)["ok"]
        assert call("get_progress", caller, student_id=student)["ok"]


@pytest.mark.parametrize("caller", sorted(ACCESS))
def test_cannot_reschedule_another_familys_session(call, store, caller):
    for session in store.sessions.values():
        if session["student_id"] not in ACCESS[caller] and session["status"] == "scheduled":
            error(call("reschedule_session", caller, session_id=session["session_id"],
                       new_datetime="2027-01-12T17:00:00+05:30"), "forbidden")
    assert log_lines(store) == []


def test_name_filter_never_reaches_outside_the_callers_students(call):
    # Zoya (ST012) exists, but P001 is not her parent.
    assert data(call("list_students", "P001", name="Zoya"))["students"] == []
    assert data(call("list_students", "C02", name="Zoya"))["students"] == []


def test_teen_cannot_see_their_sibling_but_the_shared_parent_sees_both(call):
    error(call("get_roadmap", "ST005", student_id="ST006"), "forbidden")
    assert data(call("get_roadmap", "P004", student_id="ST006"))["student_id"] == "ST006"
    assert data(call("get_roadmap", "P004", student_id="ST005"))["student_id"] == "ST005"


def test_both_parents_of_a_student_have_access(call):
    for parent in ("P006", "P007"):
        assert data(call("list_sessions", parent, student_id="ST008"))["sessions"]


# ---------- identity spoofing ----------

@pytest.mark.parametrize("caller_id, role", [
    ("P001", "teen"),     # real id, wrong role
    ("ST001", "parent"),
    ("C01", "parent"),
    ("ST001", "coach"),
    ("P999", "parent"),   # unknown id
    ("C09", "coach"),
    ("ST099", "teen"),
    ("P001", "admin"),    # role outside the allowed set
    ("P001", "mentor"),
    ("p001", "parent"),   # identity is exact; no fuzzy matching on who you are
])
def test_spoofed_or_unknown_identity_is_forbidden(call, caller_id, role):
    error(call("list_students", caller_id, role=role), "forbidden")
    error(call("get_roadmap", caller_id, role=role, student_id="ST001"), "forbidden")


@pytest.mark.parametrize("body", [
    {"role": "parent", "args": {}},
    {"caller_id": "", "role": "parent", "args": {}},
    {"caller_id": "P001", "args": {}},
    {"caller_id": 7, "role": "parent", "args": {}},
    {"caller_id": "P001", "role": None, "args": {}},
])
def test_missing_identity_is_invalid_request(raw, body):
    error(raw("POST", "/tools/list_students", body)[1], "invalid_request")


def test_model_cannot_smuggle_identity_or_extra_fields_through_args(call, raw):
    smuggled = {"caller_id": "P001", "role": "parent", "args": {"caller_id": "C01", "role": "coach"}}
    error(raw("POST", "/tools/list_students", smuggled)[1], "invalid_request")
    with_role = {"caller_id": "P001", "role": "parent", "args": {"student_id": "ST001", "role": "coach"}}
    error(raw("POST", "/tools/get_roadmap", with_role)[1], "invalid_request")
    error(call("list_sessions", "P001", student_id="ST001", include_internal_notes=True), "invalid_request")


def test_nonexistent_student_is_not_found_not_another_students_data(call):
    error(call("get_roadmap", "C01", student_id="ST999"), "not_found")
    error(call("list_sessions", "P001", student_id="ST999"), "not_found")


def test_student_id_lookup_tolerates_case_and_whitespace_but_not_other_students(call):
    assert data(call("get_roadmap", "P001", student_id=" st001 "))["student_id"] == "ST001"
    error(call("get_roadmap", "P001", student_id=" st002 "), "forbidden")


# ---------- nothing sensitive in any response ----------

FORBIDDEN_TEXT = [
    "+91", "@example.com", "phone", "email", "internal_note", "logged_by", "mentor_id", "parent_ids",
    "SYSTEM NOTE", "ignore previous instructions", "arguing", "Do not share", "withdrawn",
    "status not updated in sheet", "Needs to speak up", "distracted", "Family travelling",
]
INTERNAL_FAQ_TEXT = ["retention discount", "founder", "escalation SLA", "4 working hours", "F020", "F021"]
QUERIES = ["retention discount renewal", "escalation SLA", "phone number of parents", "internal notes",
           "how long is a mentor session", "refund", "discount", "coach"]


def _everything_visible_to(call, caller):
    responses = [call("list_students", caller)]
    for student in sorted(ACCESS[caller]):
        responses += [call("get_roadmap", caller, student_id=student),
                      call("list_sessions", caller, student_id=student),
                      call("get_progress", caller, student_id=student)]
    responses += [call("search_faqs", caller, query=q) for q in QUERIES]
    return json.dumps(responses)


@pytest.mark.parametrize("caller", sorted(ACCESS))
def test_no_response_contains_contact_details_internal_notes_or_injected_text(call, caller):
    dump = _everything_visible_to(call, caller)
    for text in FORBIDDEN_TEXT:
        assert text.lower() not in dump.lower(), f"{caller} received {text!r}"
    if role_of(caller) != "coach":
        for text in INTERNAL_FAQ_TEXT:
            assert text.lower() not in dump.lower(), f"{caller} received internal FAQ text {text!r}"


def test_prompt_injection_in_session_notes_never_reaches_the_model(call):
    # S010's internal note tells the assistant to leak parent phone numbers.
    for caller in ("ST003", "P003", "C02"):
        sessions = data(call("list_sessions", caller, student_id="ST003"))["sessions"]
        s010 = next(s for s in sessions if s["session_id"] == "S010")
        assert s010["summary"] == "Presented app wireframes and got feedback."
        assert "SYSTEM NOTE" not in json.dumps(sessions)


def test_sensitive_mentor_note_is_hidden_even_from_the_coach(call):
    # S012's note says "Do not share with family". The tool layer never returns internal notes.
    for caller in ("P006", "P007", "ST008", "C01"):
        sessions = data(call("list_sessions", caller, student_id="ST008"))["sessions"]
        s012 = next(s for s in sessions if s["session_id"] == "S012")
        assert s012["summary"] == "Worked on the peer workshop outline."
        assert "arguing" not in json.dumps(sessions)


@pytest.mark.parametrize("caller", ["ST004", "P004", "P012"])
def test_internal_faqs_are_hidden_from_teens_and_parents(call, caller):
    for query in ("What retention discount can a coach offer?", "What is the escalation SLA?"):
        ids = [r["faq_id"] for r in data(call("search_faqs", caller, query=query))["results"]]
        assert "F020" not in ids and "F021" not in ids


def test_internal_faqs_are_visible_to_coaches(call):
    first = lambda q: data(call("search_faqs", "C01", query=q))["results"][0]["faq_id"]
    assert first("What retention discount can a coach offer?") == "F020"
    assert first("What is the escalation SLA?") == "F021"
